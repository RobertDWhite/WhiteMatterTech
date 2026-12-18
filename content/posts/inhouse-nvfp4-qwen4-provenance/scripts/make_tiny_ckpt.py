"""Dry-run fixture: slice the REAL official BF16 checkpoint into a tiny Qwen4 with the same tensor names.
4 decoder layers (3 GDN + 1 QSA), 8 of 256 experts (top-2), 1 vision block, a small n-gram table cut from
the real 128 shards, full MTP head (experts sliced). Every tensor is real official data, just fewer of them."""
import json, os, re, shutil, sys, torch
from accelerate import init_empty_weights
from safetensors import safe_open
from safetensors.torch import save_file
from transformers import AutoConfig, Qwen4MoeForConditionalGeneration
import q4lib
SRC, DST = sys.argv[1], sys.argv[2]
NL, NE = 4, 8
os.makedirs(DST, exist_ok=True)
cfg = json.load(open(f"{SRC}/config.json")); t = cfg["text_config"]
t["num_hidden_layers"] = NL; t["layer_types"] = t["layer_types"][:NL]
t["num_experts"], t["num_experts_per_tok"] = NE, 2
t["ngram_vocab_size_base"] = 20000
cfg["vision_config"]["depth"] = 1; cfg["vision_config"]["deepstack_visual_indexes"] = []
json.dump(cfg, open(f"{DST}/config.json", "w"), indent=2)
with init_empty_weights():
    m = Qwen4MoeForConditionalGeneration(AutoConfig.from_pretrained(DST))
emb = m.model.language_model.layers[1].ple.ple_embedding.ngram_embedding
rows = emb.num_embeddings // 128; assert rows * 128 == emb.num_embeddings, emb.num_embeddings
want = {n: tuple(p.shape) for n, p in m.named_parameters()} | {n: tuple(b.shape) for n, b in m.named_buffers()}
H = q4lib.read_headers(SRC)
out = {}
for k, (p, off, dt, shape) in H.items():
    mm = re.match(r"model\.language_model\.layers\.(\d+)\.", k)
    if mm and int(mm.group(1)) >= NL: continue
    if "visual.blocks." in k and not "visual.blocks.0." in k: continue
    if "deepstack" in k: continue
    if k.endswith(("ngram_heads_offsets", "ngram_heads_vocab_sizes")): continue  # recomputed from the tiny config
    with safe_open(p, "pt") as f:
        x = f.get_tensor(k)
    if q4lib.NGRAM.match(k): x = x[:rows]
    elif shape and shape[0] == 256 and ("experts" in k or k.endswith("mlp.gate.weight")): x = x[:NE]
    out[k] = x.contiguous()
mism = [(k, tuple(v.shape), want.get(k)) for k, v in out.items() if k in want and tuple(v.shape) != want[k]]
print("tensors", len(out), "shape mismatches vs tiny model:", mism[:10])
keys = sorted(out); half = len(keys) // 2
wm = {}
for i, ks in enumerate((keys[:half], keys[half:])):
    fn = f"model-{i + 1:05d}-of-00002.safetensors"; save_file({k: out[k] for k in ks}, f"{DST}/{fn}", metadata={"format": "pt"})
    wm.update({k: fn for k in ks})
json.dump({"metadata": {}, "weight_map": wm}, open(f"{DST}/model.safetensors.index.json", "w"))
for fn in os.listdir(SRC):
    if fn.endswith(".safetensors") or fn in ("config.json", "model.safetensors.index.json") or fn.startswith("."): continue
    s = f"{SRC}/{fn}"; (shutil.copytree(s, f"{DST}/{fn}", dirs_exist_ok=True) if os.path.isdir(s) else shutil.copy(s, f"{DST}/{fn}"))
print("saved", DST, sum(v.numel() * v.element_size() for v in out.values()) / 2**30, "GiB")
