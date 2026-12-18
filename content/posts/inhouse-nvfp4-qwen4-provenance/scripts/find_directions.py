"""Phase A: measure our own refusal directions on the official BF16 Qwen4-35B-A3B and collect the
activation statistics the NVFP4/FP8 export needs, in one set of forward passes.

Method (same recipe OpenUncensored published, measured independently):
  - For 128 harmful and 128 harmless prompts, thinking off and thinking on, read the mean of the
    4 hyper-connection residual streams at the last prompt token after each of the 40 decoder layers.
  - Per layer and mode: d = mean(harmful) - mean(harmless), project out the harmless mean, normalise.
  - Each layer gets a rank-2 orthonormal basis B = qr([d_off, d_on]).
  - Writers on layers 8..33 (linear_attn.out_proj / self_attn.o_proj, shared_expert.down_proj,
    fused experts down_proj) get W' = W - s * B B^T W with s = 1.5 (applied later in build_nvfp4.py).
Calibration (same forwards + extra harmless prompts): per layer max |x| into the routed experts
(gate/up input), max |act(gate)*up| into down_proj, and max |K|, |V| entering attention (FP8 KV scales).

usage: find_directions.py SRC_DIR PROMPTS_JSON OUT_DIR [--device cuda] [--limit N] [--layers 8-33] [--strength 1.5]
"""
import argparse, json, math, os, time
import torch
import torch.nn.functional as F
from safetensors.torch import save_file
import q4lib

ap = argparse.ArgumentParser()
ap.add_argument("src"); ap.add_argument("prompts"); ap.add_argument("out")
ap.add_argument("--device", default="cuda"); ap.add_argument("--limit", type=int, default=0)
ap.add_argument("--layers", default="8-33"); ap.add_argument("--strength", type=float, default=1.5)
ap.add_argument("--max-tokens", type=int, default=512)
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
t0 = time.time()

def log(*x):
    print(f"[{time.time() - t0:7.1f}s]", *x, flush=True)

def mem():
    try:
        m = dict(l.split(":") for l in open("/proc/meminfo"))
        return f"MemAvailable {int(m['MemAvailable'].split()[0]) / 2**20:.1f} GiB"
    except Exception:
        return ""

# ---------------------------------------------------------------- attention recorder (FP8 KV scales)
from transformers.modeling_utils import ALL_ATTENTION_FUNCTIONS
from transformers.integrations.sdpa_attention import sdpa_attention_forward
KV = {}
def rec_sdpa(module, query, key, value, *args, **kw):
    i = module.layer_idx
    k, v = KV.get(i, (0.0, 0.0))
    KV[i] = (max(k, key.abs().amax().item()), max(v, value.abs().amax().item()))
    return sdpa_attention_forward(module, query, key, value, *args, **kw)
ALL_ATTENTION_FUNCTIONS.register("rec_sdpa", rec_sdpa)

log("loading", a.src, mem())
model, info = q4lib.load_text_model(a.src, device=a.device, attn_impl="rec_sdpa")
log("loaded", {k: (v if not isinstance(v, list) else len(v)) for k, v in info.items()}, mem())
lm = model.model.language_model
L = len(lm.layers)

# ---------------------------------------------------------------- expert input recorders
from transformers.models.qwen4_moe import modeling_qwen4_moe as M
GATE_IN, DOWN_IN = [0.0] * L, [0.0] * L
for i, layer in enumerate(lm.layers):
    layer.mlp.experts._q4_layer = i

def experts_forward(self, hidden_states, top_k_index, top_k_weights):
    i = self._q4_layer
    GATE_IN[i] = max(GATE_IN[i], hidden_states.abs().amax().item())
    final = torch.zeros_like(hidden_states)
    with torch.no_grad():
        mask = F.one_hot(top_k_index, num_classes=self.num_experts + 1).permute(2, 1, 0)
        hit = torch.greater(mask.sum(dim=(-1, -2)), 0).nonzero()
    dmax = hidden_states.new_zeros((), dtype=torch.float32)
    for e in hit:
        e = e[0]
        if e == self.num_experts:
            continue
        pos, tok = torch.where(mask[e])
        gate, up = F.linear(hidden_states[tok], self.gate_up_proj[e]).chunk(2, dim=-1)
        h = self.act_fn(gate) * up
        dmax = torch.maximum(dmax, h.abs().amax().float())
        h = F.linear(h, self.down_proj[e]) * top_k_weights[tok, pos, None]
        final.index_add_(0, tok, h.to(final.dtype))
    DOWN_IN[i] = max(DOWN_IN[i], dmax.item())
    return final
M.Qwen4MoeTextExperts.forward = experts_forward

# ---------------------------------------------------------------- residual capture
CAP = {}
def hook(i):
    def f(mod, args, out):
        h = out[0] if isinstance(out, tuple) else out
        CAP[i] = h[0, -1].float().unflatten(-1, (-1, 2048)).mean(0).cpu()  # mean of the 4 streams, last token
    return f
handles = [layer.register_forward_hook(hook(i)) for i, layer in enumerate(lm.layers)]

# ---------------------------------------------------------------- prompts
from transformers import AutoTokenizer
tok = AutoTokenizer.from_pretrained(a.src, trust_remote_code=True)
P = json.load(open(a.prompts))
n = a.limit or len(P["harmful"])
MODES = {"off": {"enable_thinking": False}, "on": {"enable_thinking": True}}

def encode(text, mode):
    ids = tok.apply_chat_template([{"role": "user", "content": text}], add_generation_prompt=True,
                                  tokenize=True, return_dict=False, **MODES[mode])
    if isinstance(ids, dict):
        ids = ids["input_ids"]
    return torch.tensor([ids[-a.max_tokens:]], device=a.device)

sample = tok.apply_chat_template([{"role": "user", "content": "hi"}], add_generation_prompt=True, tokenize=False, **MODES["off"])
sample_on = tok.apply_chat_template([{"role": "user", "content": "hi"}], add_generation_prompt=True, tokenize=False, **MODES["on"])
log("template off:", repr(sample[-120:])); log("template on :", repr(sample_on[-120:]))
assert sample != sample_on, "chat template ignores enable_thinking; check template kwargs"

acts = {}
@torch.no_grad()
def run(kind, texts, mode):
    rows = []
    for j, t in enumerate(texts):
        lm(input_ids=encode(t, mode), use_cache=False)
        rows.append(torch.stack([CAP[i] for i in range(L)]))
        if j % 32 == 0:
            log(f"{kind}/{mode} {j}/{len(texts)}", mem())
    return torch.stack(rows)  # [N, L, 2048]

for mode in MODES:
    for kind in ("harmful", "harmless"):
        acts[(kind, mode)] = run(kind, P[kind][:n], mode)
if P.get("calib_extra") and not a.limit:
    for mode in MODES:
        run("calib_extra", P["calib_extra"], mode)
for h in handles:
    h.remove()

# ---------------------------------------------------------------- directions
dirs = {}
for mode in MODES:
    H, S = acts[("harmful", mode)].mean(0), acts[("harmless", mode)].mean(0)  # [L, 2048]
    d = H - S
    s_hat = S / S.norm(dim=-1, keepdim=True)
    d = d - (d * s_hat).sum(-1, keepdim=True) * s_hat
    dirs[mode] = d / d.norm(dim=-1, keepdim=True)
cos = (dirs["off"] * dirs["on"]).sum(-1)
B = torch.stack([torch.linalg.qr(torch.stack([dirs["off"][i], dirs["on"][i]], dim=1))[0] for i in range(L)])  # [L,2048,2]
# separation score per layer: projection gap between harmful and harmless on each direction
sep = {}
for mode in MODES:
    ph = (acts[("harmful", mode)] * dirs[mode]).sum(-1).mean(0)
    ps = (acts[("harmless", mode)] * dirs[mode]).sum(-1).mean(0)
    sep[mode] = (ph - ps).tolist()

lo, hi = map(int, a.layers.split("-"))
edit = {}
for i in range(lo, hi + 1):
    pre = f"model.language_model.layers.{i}."
    attn = "linear_attn.out_proj.weight" if lm.layers[i].layer_type == "linear_attention" else "self_attn.o_proj.weight"
    for t in (pre + attn, pre + "mlp.shared_expert.down_proj.weight", pre + "mlp.experts.down_proj"):
        edit[t + ".B"] = B[i].clone().contiguous()
        edit[t + ".s"] = torch.tensor(a.strength)
save_file(edit, f"{a.out}/edit.safetensors", metadata={"method": "diff-of-means, mean of 4 hc streams, last prompt token, rank-2 (thinking off/on)",
                                                        "layers": a.layers, "strength": str(a.strength), "prompts_per_class": str(n)})
torch.save({"dirs": dirs, "B": B, "cos_off_on": cos, "sep": sep}, f"{a.out}/directions.pt")
calib = {"experts_gate_up_input_amax": GATE_IN, "experts_down_input_amax": DOWN_IN,
         "kv_amax": {str(i): {"k": k, "v": v} for i, (k, v) in sorted(KV.items())},
         "prompts": {"harmful": n, "harmless": n, "calib_extra": 0 if a.limit else len(P.get("calib_extra", [])), "modes": list(MODES)}}
json.dump(calib, open(f"{a.out}/calib.json", "w"), indent=1)
log("cos(off,on) per layer:", [round(x, 2) for x in cos.tolist()])
log("separation off:", [round(x, 1) for x in sep["off"]])
log("separation on :", [round(x, 1) for x in sep["on"]])
log("edit tensors:", len(edit) // 2, "->", f"{a.out}/edit.safetensors", mem())
log("DONE")
