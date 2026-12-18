"""Shared helpers for the in-house Qwen4-35B-A3B uncensored NVFP4 build.

- read_headers(): safetensors headers of a checkpoint dir -> {name: (path, abs_offset, dtype, shape)}
- MemmapShardedEmbedding: the 20.5B-parameter PLE n-gram table stays on disk (numpy memmap of the
  BF16 shards); a lookup only touches the rows it needs, so the table costs page cache, not 41 GB RAM.
- load_text_model(): builds Qwen4MoeForConditionalGeneration with params on meta, loads every other
  tensor straight from the official safetensors onto `device`, and swaps in the memmapped n-gram table.
"""
import json, os, re, struct
import numpy as np
import torch
from safetensors import safe_open

DT = {"BF16": (np.uint16, torch.bfloat16), "F32": (np.float32, torch.float32), "F16": (np.uint16, torch.float16),
      "I64": (np.int64, torch.int64), "I32": (np.int32, torch.int32), "U8": (np.uint8, torch.uint8)}
NGRAM = re.compile(r"(.*\.ple_embedding\.ngram_embedding)\.shard_(\d+)\.weight$")


def read_headers(d):
    ix = json.load(open(f"{d}/model.safetensors.index.json"))["weight_map"]
    out = {}
    for shard in sorted(set(ix.values())):
        p = f"{d}/{shard}"
        with open(p, "rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            h = json.loads(f.read(n))
        for k, v in h.items():
            if k == "__metadata__":
                continue
            a, b = v["data_offsets"]
            out[k] = (p, 8 + n + a, v["dtype"], v["shape"])
    return out


def memmap_tensor(entry):
    p, off, dt, shape = entry
    npdt, tdt = DT[dt]
    count = int(np.prod(shape)) if shape else 1
    arr = np.memmap(p, dtype=npdt, mode="r", offset=off, shape=(count,))
    return torch.from_numpy(arr).view(tdt).view(*shape) if shape else torch.from_numpy(arr).view(tdt).reshape(())


class MemmapShardedEmbedding(torch.nn.Module):
    """Row gather over K on-disk shards [rows_k, dim]; output on CPU (the PLE forward moves it)."""

    def __init__(self, parts):
        super().__init__()
        self.parts = parts
        sizes = [p.shape[0] for p in parts]
        self.offsets = torch.tensor([0] + list(np.cumsum(sizes)), dtype=torch.long)
        self.num_embeddings, self.embedding_dim = int(self.offsets[-1]), parts[0].shape[1]
        self.register_buffer("weight", torch.zeros(1, dtype=torch.bfloat16), persistent=False)  # device marker = cpu

    def forward(self, ids):
        flat = ids.reshape(-1).cpu()
        shard = torch.bucketize(flat, self.offsets[1:], right=True)
        out = torch.empty(flat.numel(), self.embedding_dim, dtype=torch.bfloat16)
        for s in shard.unique().tolist():
            m = shard == s
            out[m] = self.parts[s][flat[m] - self.offsets[s]]
        return out.view(*ids.shape, self.embedding_dim)


def ngram_parts(headers):
    groups = {}
    for k, e in headers.items():
        m = NGRAM.match(k)
        if m:
            groups.setdefault(m.group(1), {})[int(m.group(2))] = e
    return {mod: [memmap_tensor(g[i]) for i in range(len(g))] for mod, g in groups.items()}


def load_text_model(d, device="cuda", attn_impl="sdpa", config=None):
    from accelerate import init_empty_weights
    from transformers import AutoConfig, Qwen4MoeForConditionalGeneration

    cfg = config or AutoConfig.from_pretrained(d)
    cfg._attn_implementation = attn_impl
    cfg.text_config._attn_implementation = attn_impl
    with init_empty_weights(include_buffers=False):
        model = Qwen4MoeForConditionalGeneration(cfg)
    model.eval().requires_grad_(False)
    headers = read_headers(d)
    params = dict(model.named_parameters())
    ng = ngram_parts(headers)
    loaded, skipped = 0, []
    by_file = {}
    for name in params:
        if "ngram_embedding" in name:
            continue
        if name not in headers:
            skipped.append(name)
            continue
        by_file.setdefault(headers[name][0], []).append(name)
    sd = {}
    for path, names in by_file.items():
        with safe_open(path, "pt", device=str(device)) as f:
            for n in names:
                sd[n] = f.get_tensor(n)
                loaded += 1
    missing, unexpected = model.load_state_dict(sd, strict=False, assign=True)
    del sd
    # persistent buffers stored in the checkpoint (e.g. PLE layer_multipliers) override __init__ values
    for bname, buf in list(model.named_buffers()):
        mod_name, _, attr = bname.rpartition(".")
        mod = model.get_submodule(mod_name)
        if bname in headers and "ngram_embedding" not in bname:
            with safe_open(headers[bname][0], "pt") as f:
                mod._buffers[attr] = f.get_tensor(bname).to(device)
        elif buf.device.type != "meta":
            mod._buffers[attr] = buf.to(device)
    for mod_path, parts in ng.items():
        hf_path = mod_path  # checkpoint name == module path
        parent = model.get_submodule(hf_path.rpartition(".")[0])
        emb = getattr(parent, "ngram_embedding")
        mm = MemmapShardedEmbedding(parts)
        assert mm.num_embeddings == emb.num_embeddings and mm.embedding_dim == emb.embedding_dim, (
            mm.num_embeddings, emb.num_embeddings, mm.embedding_dim, emb.embedding_dim)
        parent.ngram_embedding = mm
    still_meta = [n for n, p in model.named_parameters() if p.device.type == "meta"]
    vis_or_mtp = [n for n in still_meta if "visual" in n]
    assert not [n for n in still_meta if "visual" not in n], still_meta[:10]
    return model, {"loaded": loaded, "skipped_not_in_ckpt": skipped, "meta_visual": len(vis_or_mtp)}
