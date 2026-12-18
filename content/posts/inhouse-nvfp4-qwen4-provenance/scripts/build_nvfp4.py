"""Phase B: stream the official BF16 checkpoint tensor by tensor, apply our edit, and write the
mixed-precision checkpoint vLLM serves with --quantization modelopt_mixed. Quantization math is
NVIDIA ModelOpt's own (NVFP4QTensor / MXFP8QTensor from nvidia-modelopt), so packing and scale
layouts are exactly what ModelOpt's exporter writes. Memory: one tensor at a time.

  MXFP8 W8A8 (E8M0 scale / 32): linear_attn.{in_proj_qkv,in_proj_z,out_proj}, self_attn.{q,k,v,o}_proj
  NVFP4 (E4M3 scale / 16, fp32 global): routed experts, split per expert into gate/up/down;
        gate and up share weight_scale_2; input_scale = layer activation amax / (6 * 448)
  FP8 KV: k_scale / v_scale = amax / 448 on full-attention layers
  FP8 n-gram table: E4M3 with one shared bf16 scale over all 128 shards
  BF16 (copied): everything else, including the MTP head (Qwen rev c93e56b8 MTP weights) and vision.

usage: build_nvfp4.py SRC_BF16 EDIT_SAFETENSORS CALIB_JSON OUT_DIR [--device cuda] [--no-edit]
"""
import argparse, json, os, re, shutil, time
import torch
from safetensors import safe_open
from safetensors.torch import save_file
import modelopt
from modelopt.torch.quantization.qtensor import NVFP4QTensor, MXFP8QTensor
import q4lib

ap = argparse.ArgumentParser()
ap.add_argument("src"); ap.add_argument("edit"); ap.add_argument("calib"); ap.add_argument("out")
ap.add_argument("--device", default="cuda"); ap.add_argument("--no-edit", action="store_true")
ap.add_argument("--shard-gb", type=float, default=5.0)
ap.add_argument("--act-headroom", type=float, default=2.0, help="multiply measured activation/KV amax (short calibration prompts under-read long-context peaks)")
a = ap.parse_args()
t0 = time.time()
def log(*x): print(f"[{time.time() - t0:7.1f}s]", *x, flush=True)

E4M3_MAX, E2M1_MAX = 448.0, 6.0
dev = torch.device(a.device)
H = q4lib.read_headers(a.src)
cfg = json.load(open(f"{a.src}/config.json"))
tcfg = cfg["text_config"]
L = tcfg["num_hidden_layers"]
layer_types = tcfg["layer_types"]
calib = json.load(open(a.calib))
P = "model.language_model.layers."

edit = {}
if not a.no_edit:
    with safe_open(a.edit, "pt") as f:
        for k in f.keys():
            edit[k] = f.get_tensor(k)
targets = {k[:-2] for k in edit if k.endswith(".B")}
log(f"{len(H)} source tensors, {len(targets)} edit targets, modelopt {modelopt.__version__}")

MXFP8_RE = re.compile(r"^model\.language_model\.layers\.(\d+)\.(linear_attn\.(in_proj_qkv|in_proj_z|out_proj)|self_attn\.[qkvo]_proj)\.weight$")
EXP_RE = re.compile(r"^model\.language_model\.layers\.(\d+)\.mlp\.experts\.(gate_up_proj|down_proj)$")

def get(name):
    p, _, _, _ = H[name]
    with safe_open(p, "pt", device=str(dev)) as f:
        return f.get_tensor(name)

def apply_edit(name, w):
    if name not in targets:
        return w, False
    B = edit[name + ".B"].to(dev, torch.float32); s = float(edit[name + ".s"])
    w32 = w.float()
    if w32.dim() == 3:  # fused experts [E, out=2048, in]
        w32 = w32 - s * torch.einsum("hk,gk,egi->ehi", B, B, w32)
    else:
        w32 = w32 - s * B @ (B.T @ w32)
    return w32, True

def nvfp4(w, s2):
    q, sc, s2 = NVFP4QTensor.quantize(w.float(), 16, weights_scaling_factor_2=s2.float())
    return q._quantized_data.contiguous(), sc.contiguous(), s2.float().reshape(())

# ------------------------------------------------------------------ writer
os.makedirs(a.out, exist_ok=True)
shard_limit = int(a.shard_gb * 2**30)
buf, buf_bytes, shard_files, wmap, total = {}, 0, [], {}, 0
def emit(name, t):
    global buf, buf_bytes, total
    t = t.detach().to("cpu").clone().contiguous()  # shared scale tensors must not alias
    buf[name] = t
    n = t.numel() * t.element_size()
    buf_bytes += n; total += n
    if buf_bytes >= shard_limit:
        flush()
def flush():
    global buf, buf_bytes
    if not buf:
        return
    fn = f"model-{len(shard_files) + 1:05d}.safetensors"
    save_file(buf, f"{a.out}/{fn}", metadata={"format": "pt"})
    for k in buf: wmap[k] = fn
    shard_files.append(fn)
    log(f"wrote {fn} ({buf_bytes / 2**30:.2f} GiB, {len(buf)} tensors)")
    buf, buf_bytes = {}, 0

# ------------------------------------------------------------------ main loop
stats = {"mxfp8": 0, "nvfp4_experts": 0, "edited": [], "copied": 0, "kv": 0}
ngram = sorted([k for k in H if q4lib.NGRAM.match(k)], key=lambda k: int(q4lib.NGRAM.match(k).group(2)))
order = [k for k in H if k not in set(ngram)]
order.sort(key=lambda k: (0, int(k.split(".")[3]), k) if k.startswith(P) else (1, 0, k))
for name in order:
    w = get(name)
    w, was_edited = apply_edit(name, w)
    if was_edited:
        stats["edited"].append(name)
    m = MXFP8_RE.match(name); e = EXP_RE.match(name)
    if m:
        q, sc = MXFP8QTensor.quantize(w.float())
        base = name[: -len(".weight")]
        emit(base + ".weight", q._quantized_data); emit(base + ".weight_scale", sc)
        stats["mxfp8"] += 1
        if base.endswith("self_attn.k_proj") or base.endswith("self_attn.v_proj"):
            li = m.group(1); kv = calib["kv_amax"].get(li)
            if kv:
                kind = "k" if base.endswith("k_proj") else "v"
                emit(f"{base}.{kind}_scale", torch.tensor(a.act_headroom * kv[kind] / E4M3_MAX, dtype=torch.float32))
                stats["kv"] += 1
    elif e:
        li, kind = int(e.group(1)), e.group(2)
        pre = f"{P}{li}.mlp.experts."
        w = w.float()
        if kind == "gate_up_proj":
            inter = w.shape[1] // 2
            in_s = torch.tensor(a.act_headroom * calib["experts_gate_up_input_amax"][li] / (E2M1_MAX * E4M3_MAX), dtype=torch.float32)
            for x in range(w.shape[0]):
                g, u = w[x, :inter], w[x, inter:]
                s2 = torch.maximum(g.abs().amax(), u.abs().amax()) / (E2M1_MAX * E4M3_MAX)  # shared global scale
                for nm, t in (("gate_proj", g), ("up_proj", u)):
                    q, sc, s2o = nvfp4(t, s2)
                    emit(f"{pre}{x}.{nm}.weight", q); emit(f"{pre}{x}.{nm}.weight_scale", sc)
                    emit(f"{pre}{x}.{nm}.weight_scale_2", s2o); emit(f"{pre}{x}.{nm}.input_scale", in_s)
        else:
            in_s = torch.tensor(a.act_headroom * calib["experts_down_input_amax"][li] / (E2M1_MAX * E4M3_MAX), dtype=torch.float32)
            for x in range(w.shape[0]):
                t = w[x]
                q, sc, s2o = nvfp4(t, t.abs().amax() / (E2M1_MAX * E4M3_MAX))
                emit(f"{pre}{x}.down_proj.weight", q); emit(f"{pre}{x}.down_proj.weight_scale", sc)
                emit(f"{pre}{x}.down_proj.weight_scale_2", s2o); emit(f"{pre}{x}.down_proj.input_scale", in_s)
        stats["nvfp4_experts"] += 1
    else:
        emit(name, w.to(torch.bfloat16) if was_edited else w)
        stats["copied"] += 1
    del w
    if dev.type == "cuda":
        torch.cuda.empty_cache()

# ------------------------------------------------------------------ n-gram table -> FP8, one shared scale
if ngram:
    amax = torch.zeros((), device=dev)
    for k in ngram:
        amax = torch.maximum(amax, get(k).abs().amax().float())
    scale = (amax / E4M3_MAX).to(torch.float32)
    log(f"ngram: {len(ngram)} shards, amax {amax.item():.5f}, scale {scale.item():.6g}")
    for k in ngram:
        emit(k, (get(k).float() / scale).clamp(-E4M3_MAX, E4M3_MAX).to(torch.float8_e4m3fn))
    mod = q4lib.NGRAM.match(ngram[0]).group(1)
    emit(mod + ".weight_scale", scale.to(torch.bfloat16).reshape(1))
flush()

# ------------------------------------------------------------------ configs
mx, ex = [], []
excl = ["lm_head", "model.language_model.embed_tokens", "model.language_model.hyper_connection_mixer*"]
ple_ids = [i - 1 for i in tcfg.get("ple_layer_ids", [])]
for i in range(L):
    pre = f"{P}{i}."
    if layer_types[i] == "linear_attention":
        mx += [pre + "linear_attn.in_proj_qkv", pre + "linear_attn.in_proj_z", pre + "linear_attn.out_proj"]
    else:
        mx += [pre + f"self_attn.{x}_proj" for x in "qkvo"]
    ex.append(pre + "mlp.experts")
    excl += [pre + "attn_hyper_connection*", pre + "mlp.gate", pre + "mlp.shared_expert*", pre + "mlp.shared_expert_gate",
             pre + "mlp_hyper_connection*"]
    excl += ([pre + "linear_attn.conv1d", pre + "linear_attn.in_proj_a", pre + "linear_attn.in_proj_b"]
             if layer_types[i] == "linear_attention" else [pre + "self_attn.indexer*"])
    if i in ple_ids:
        excl += [pre + "ple.conv1d", pre + "ple.key_proj", pre + "ple.value_proj"]
excl.append("model.visual*")
ng_mod = [q4lib.NGRAM.match(ngram[0]).group(1)] if ngram else []
ql = {m: {"quant_algo": "MXFP8", "group_size": 32} for m in mx}
ql.update({m: {"quant_algo": "NVFP4", "group_size": 16} for m in ex})
ql.update({m: {"quant_algo": "FP8"} for m in ng_mod})
producer = {"name": "modelopt", "version": modelopt.__version__}
qc = {"config_groups": {
        "group_0": {"input_activations": {"dynamic": True, "num_bits": 8, "type": "float", "group_size": 32, "strategy": "group"},
                    "weights": {"dynamic": False, "num_bits": 8, "type": "float", "group_size": 32, "strategy": "group"}, "targets": mx},
        "group_1": {"input_activations": {"dynamic": False, "num_bits": 4, "type": "float", "group_size": 16},
                    "weights": {"dynamic": False, "num_bits": 4, "type": "float", "group_size": 16}, "targets": ex},
        **({"group_2": {"weights": {"dynamic": False, "num_bits": 8, "type": "float"}, "targets": ng_mod}} if ng_mod else {})},
      "quantized_layers": ql, "ignore": excl, "quant_algo": "MIXED_PRECISION",
      "kv_cache_scheme": {"dynamic": False, "num_bits": 8, "type": "float"}, "producer": producer, "quant_method": "modelopt"}
cfg["quantization_config"] = qc
json.dump(cfg, open(f"{a.out}/config.json", "w"), indent=2)
json.dump({"producer": producer, "quantization": {"quant_algo": "MIXED_PRECISION", "kv_cache_quant_algo": "FP8",
           "quantized_layers": ql, "exclude_modules": excl}}, open(f"{a.out}/hf_quant_config.json", "w"), indent=2)
json.dump({"metadata": {"total_size": total}, "weight_map": dict(sorted(wmap.items()))},
          open(f"{a.out}/model.safetensors.index.json", "w"), indent=2)
for fn in os.listdir(a.src):
    if fn.endswith(".safetensors") or fn in ("config.json", "model.safetensors.index.json") or fn.startswith("."):
        continue
    s = f"{a.src}/{fn}"
    (shutil.copytree(s, f"{a.out}/{fn}", dirs_exist_ok=True) if os.path.isdir(s) else shutil.copy(s, f"{a.out}/{fn}"))
stats["edited"] = len(stats["edited"])
json.dump({"stats": stats, "edit": None if a.no_edit else os.path.abspath(a.edit), "calib": os.path.abspath(a.calib),
           "src": os.path.abspath(a.src), "act_headroom": a.act_headroom, "modelopt": modelopt.__version__, "torch": torch.__version__},
          open(f"{a.out}/build_info.json", "w"), indent=1)
log("stats", stats, f"total {total / 2**30:.2f} GiB in {len(shard_files)} shards")
log("DONE")
