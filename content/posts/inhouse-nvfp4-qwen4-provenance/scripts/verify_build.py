"""Verify an in-house build against (1) the official BF16 source, (2) the layout vLLM already serves
(the old stock checkpoint is used only as a *format* reference: names, shapes, dtypes, quant config),
and (3) the edit. Optionally compares our refusal subspace with OpenUncensored's published one.

usage: verify_build.py OUT SRC_BF16 EDIT [--ref STOCK_NVFP4_DIR] [--their-edit PATH] [--device cuda]
"""
import argparse, json, random, re
import torch
from safetensors import safe_open
import q4lib

ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("src"); ap.add_argument("edit")
ap.add_argument("--ref"); ap.add_argument("--their-edit"); ap.add_argument("--device", default="cuda")
a = ap.parse_args()
dev = a.device
O, S = q4lib.read_headers(a.out), q4lib.read_headers(a.src)
ok = True
def check(cond, msg):
    global ok
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    ok &= bool(cond)
def get(H, k):
    with safe_open(H[k][0], "pt", device=dev) as f:
        return f.get_tensor(k)

# ---- 1. layout vs the format reference
if a.ref:
    R = q4lib.read_headers(a.ref)
    ko, kr = set(O), set(R)
    check(ko == kr, f"tensor names identical to serving layout ({len(ko)} vs {len(kr)}; only-ours {sorted(ko - kr)[:5]}, only-ref {sorted(kr - ko)[:5]})")
    bad = [k for k in ko & kr if (O[k][2], O[k][3]) != (R[k][2], R[k][3])]
    check(not bad, f"dtypes and shapes identical ({len(bad)} differ: {[(k, O[k][2:], R[k][2:]) for k in bad[:5]]})")
    co, cr = json.load(open(f"{a.out}/config.json")), json.load(open(f"{a.ref}/config.json"))
    qo, qr = co["quantization_config"], cr["quantization_config"]
    check(qo["quantized_layers"] == qr["quantized_layers"], "quantized_layers identical")
    check(set(qo["ignore"]) == set(qr["ignore"]), f"ignore list identical (diff {sorted(set(qo['ignore']) ^ set(qr['ignore']))[:6]})")
    for g in qr["config_groups"]:
        check({k: v for k, v in qo["config_groups"][g].items() if k != "targets"} == {k: v for k, v in qr["config_groups"][g].items() if k != "targets"}
              and set(qo["config_groups"][g]["targets"]) == set(qr["config_groups"][g]["targets"]), f"config_groups.{g} identical")
    check({k: v for k, v in co.items() if k != "quantization_config"} == {k: v for k, v in cr.items() if k != "quantization_config"}, "rest of config.json identical")

# ---- 2. BF16-derived tensors: copies are byte-identical, quantized ones dequantize close to source
copied = [k for k in O if k in S and O[k][2] == S[k][2] and O[k][3] == S[k][3]]
random.seed(0)
edit = {}
with safe_open(a.edit, "pt") as f:
    for k in f.keys(): edit[k] = f.get_tensor(k)
targets = {k[:-2] for k in edit if k.endswith(".B")}
plain = [k for k in copied if k not in targets and not q4lib.NGRAM.match(k)]
diff = [k for k in random.sample(plain, min(200, len(plain))) if not torch.equal(get(O, k), get(S, k))]
check(not diff, f"{len(plain)} unquantized tensors: 200 sampled byte-identical to official BF16 ({diff[:3]})")

def deq_nvfp4(base):
    q, sc, s2 = get(O, base + ".weight"), get(O, base + ".weight_scale"), get(O, base + ".weight_scale_2")
    lut = torch.tensor([0, .5, 1, 1.5, 2, 3, 4, 6, -0., -.5, -1, -1.5, -2, -3, -4, -6], device=q.device)
    v = torch.stack([lut[(q & 0xF).long()], lut[(q >> 4).long()]], -1).flatten(-2)
    return (v.view(*v.shape[:-1], -1, 16) * (sc.float() * s2).unsqueeze(-1)).flatten(-2)
def deq_mxfp8(base):
    q, sc = get(O, base + ".weight"), get(O, base + ".weight_scale")
    return (q.float().view(*q.shape[:-1], -1, 32) * torch.exp2(sc.float() - 127).unsqueeze(-1)).flatten(-2)
def rel(a_, b_): return ((a_ - b_).norm() / b_.norm()).item()

P = "model.language_model.layers."
L = json.load(open(f"{a.src}/config.json"))["text_config"]["num_hidden_layers"]
types = json.load(open(f"{a.src}/config.json"))["text_config"]["layer_types"]
errs = []
for li in random.sample(range(L), min(4, L)):
    t = targets_layer = f"{P}{li}.mlp.experts.gate_up_proj"
    src = get(S, t).float()
    for x in random.sample(range(src.shape[0]), min(3, src.shape[0])):
        inter = src.shape[1] // 2
        if f"{P}{li}.mlp.experts.down_proj" in targets:
            pass
        errs.append(("nvfp4 gate", li, x, rel(deq_nvfp4(f"{P}{li}.mlp.experts.{x}.gate_proj"), src[x, :inter])))
    name = f"{P}{li}." + ("linear_attn.in_proj_qkv.weight" if types[li] == "linear_attention" else "self_attn.q_proj.weight")
    errs.append(("mxfp8", li, 0, rel(deq_mxfp8(name[:-7]), get(S, name).float())))
for e in errs: print("   ", e)
check(all(e[3] < (0.12 if e[0].startswith("nvfp4") else 0.03) for e in errs),
      "unedited quantized tensors dequantize close to BF16 (NVFP4 rel err < 0.12, MXFP8 < 0.03)")

# ---- 3. the edit: refusal component of each edited writer is |1 - s| of the original
ratios = []
for t in sorted(targets):
    B = edit[t + ".B"].to(dev, torch.float32); s = float(edit[t + ".s"])
    W = get(S, t).float()
    li = int(t.split(".")[3])
    if t.endswith("experts.down_proj"):
        xs = random.sample(range(W.shape[0]), 4)
        new = torch.stack([deq_nvfp4(f"{P}{li}.mlp.experts.{x}.down_proj") for x in xs]); W = W[xs]
        r = (torch.einsum("hk,ehi->eki", B, new).norm() / torch.einsum("hk,ehi->eki", B, W).norm()).item()
    elif "shared_expert" in t:
        r = ((B.T @ get(O, t).float()).norm() / (B.T @ W).norm()).item()
    else:
        r = ((B.T @ deq_mxfp8(t[:-7])).norm() / (B.T @ W).norm()).item()
    ratios.append((t.split("layers.")[1], round(r, 3), abs(1 - s)))
for r in ratios[:6] + ratios[-3:]: print("   ", r)
check(all(abs(r - tgt) < 0.08 for _, r, tgt in ratios), f"refusal component ratio ~|1-s| in all {len(ratios)} edited tensors (after quantization)")

# ---- 4. our subspace vs OpenUncensored's published subspace (informational)
if a.their_edit:
    th = {}
    with safe_open(a.their_edit, "pt") as f:
        for k in f.keys(): th[k] = f.get_tensor(k)
    ov = []
    for t in sorted(targets):
        if t + ".B" in th:
            Bo, Bt = edit[t + ".B"].float(), th[t + ".B"].float()
            ov.append((int(t.split(".")[3]), ((Bo.T @ Bt).norm() ** 2 / 2).item()))
    per_layer = {}
    for li, v in ov: per_layer.setdefault(li, []).append(v)
    print("INFO subspace overlap with OpenUncensored (1 = same plane, 0 = orthogonal):",
          {li: round(sum(v) / len(v), 2) for li, v in sorted(per_layer.items())})
print("OVERALL", "PASS" if ok else "FAIL")
