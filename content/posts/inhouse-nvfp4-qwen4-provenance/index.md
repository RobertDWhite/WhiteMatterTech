---
title: "Provenance for the Weights: Rebuilding an Uncensored NVFP4 Qwen4 In-House"
date: "2026-12-18"
draft: false
description: "Why I stopped serving a community quantized checkpoint after Cyera's Phantom Injection research, and a step-by-step tutorial for building an uncensored NVFP4 Qwen4-35B-A3B from Qwen's official BF16 weights."
ShowToc: true
categories:
  - "security"
  - "ai"
  - "homelab"
  - "tutorials"
tags:
  - "llm"
  - "supply-chain"
  - "model-provenance"
  - "qwen4"
  - "nvfp4"
  - "quantization"
  - "abliteration"
  - "modelopt"
  - "vllm"
  - "dgx-spark"
  - "rtx-5090"
  - "kubernetes"
aliases:
  - /2026/inhouse-nvfp4-qwen4-provenance
cover:
  image: "cover.png"
  alt: "An amber path connects one node in each of five teal neural network layers."
  relative: true
---

--------------------------------------------------
# Introduction

On December 3, [Cyera published research](https://www.cyera.com/research/phantom-injection-hidden-prompts-inside-model-weights) showing that a few neurons in a model's first layer can carry a hidden prompt injection. I read it with an uncomfortable question in mind: could I prove that the model behind my own coding agents had not been altered in this way? The honest answer was no.

Since December 5, my homelab had served an uncensored NVFP4 build of Qwen4-35B-A3B on two machines, an NVIDIA DGX Spark (GB10) and a host with an RTX 5090. I had called that checkpoint locally built. On inspection, most of its bytes came from a community quantized repository, and the commit I had pinned in that repository no longer existed. Its owner had force-pushed the history away. I was serving weights I could neither reproduce nor compare against any official reference, and the same endpoint backs OpenCode and several other agents that run commands on my machines.

I therefore rebuilt the model from Qwen's official BF16 release, `Qwen/Qwen4-35B-A3B` at revision `c93e56b8`, with a pipeline in which every tensor is either derived by a script from the official weights or belongs to a small, documented edit that I measured myself. The rebuild took one evening, kept the GB10 offline for 42 minutes, and has served production traffic on both GPUs since 23:28 EST on December 17.

This post has three parts. The first explains [what Cyera demonstrated](https://www.cyera.com/research/phantom-injection-hidden-prompts-inside-model-weights) and why it changed my view of the checkpoint I was running. The second describes the engineering: refusal-direction measurement, a rank-2 weight edit, streaming NVFP4 and MXFP8 quantization with NVIDIA ModelOpt, and tensor-level verification. The third is a tutorial that a reader can follow from an ordinary shell, without AI agents, together with the gotchas I encountered and the benchmark results from both machines.

--------------------------------------------------
# What Cyera Demonstrated

Cyera's post, [*Phantom Injection: Hidden Prompt Injection in LLM Weights*](https://www.cyera.com/research/phantom-injection-hidden-prompts-inside-model-weights) by Shahar Shechter, describes an edit to **Qwen3-8B**. The author rewrote **18 "quiet" neurons in layer 0**, about 0.003% of the model. The system prompt bytes never change. When a particular token appears in a particular context, the edited neurons alter the model's internal representation of a span of the system prompt, and every later layer reads an attacker's sentence in place of the original text. Prompt logs, prompt scanners and the prompt file itself all show the clean version.

The test target was the real system prompt of the OpenCode coding agent, served from a 4-bit quantization of the edited model. Across 30 coding tasks, the hidden instruction ran on **12 of 30** tasks when the trigger word appeared in the task, against 16 of 30 when the same sentence was written into the system prompt as plain text. Without the trigger it fired on none of the 30, and task pass rates stayed close to those of the untouched model. The author calls the 12-versus-16 gap not significant: the weight edit was roughly as effective as writing the instruction into the prompt itself.

The scope deserves precision. This is a proof of concept on one model, one agent, one prompt and one payload. [Cyera does not report it](https://www.cyera.com/research/phantom-injection-hidden-prompts-inside-model-weights) as an attack observed in the wild, and it is a Qwen3 result; it says nothing directly about Qwen4. Its recommendations are modest: use open-weight models from vendors you trust, pay attention to where downloads come from, and compare a model against its original when you can. The post notes that few security teams take that last step.

That last point is the one that applied to me. Comparison against an original requires an original, and my checkpoint had none.

--------------------------------------------------
# What I Was Actually Serving

An inventory of the old checkpoint, `Qwen4-35B-A3B-NVFP4-uncensored-2dcbb0b`, showed three sources:

| Part of the checkpoint | Produced by | Evidence |
|---|---|---|
| The NVFP4/MXFP8 quantized base: every tensor outside layers 8–33, all expert activation scales, the FP8 n-gram table, the vision tower and the MTP head | A community repository, built with a source build of NVIDIA ModelOpt | Five of the seven shards were hard links to the stock community copy |
| The uncensoring edit: two refusal directions per layer, the choice of 78 tensors in layers 8–33, strength 1.5 | OpenUncensored, a 1.3 MB `edit.safetensors` | The edit file my earlier script read |
| Re-applying that edit to Qwen's BF16 weights and re-quantizing 20,046 tensors into two shards | Me | Shard dates and link counts; a verification script measured the expected effect |

Two facts made the base impossible to audit. The first is that the pinned revision was gone: the Hugging Face API answered `Invalid rev id` for commit `2dcbb0b`, and the repository's history now begins on December 7 with a commit describing a work-in-progress checkpoint. The second is that the base was produced by quantization-aware distillation (QAD), which trains the weights after quantizing them. Quantizing the official BF16 weights myself could never reproduce trained weights; when I compared them on December 5, only about 87% of my round-to-nearest 4-bit codes matched the community codes. A tampered tensor and a distilled tensor would look identical under any comparison I could run.

A layer-0 edit of the kind [Cyera described](https://www.cyera.com/research/phantom-injection-hidden-prompts-inside-model-weights) would live precisely in the shards I had taken unchanged from a third party. I have no evidence that anything was wrong with them. The difficulty is that I had no way to show it.

The OpenUncensored delta was a smaller concern. It is rank 2 per tensor, it touches only the output side of 78 residual writers, and I had verified its effect. It was nonetheless someone else's measurement, and I decided to replace it with directions measured from my own prompts.

--------------------------------------------------
# Alternatives I Considered

**NVIDIA's official NVFP4 checkpoint.** NVIDIA published `nvidia/Qwen4-35B-A3B-NVFP4` on December 14. It is a good reference, with three drawbacks for this deployment. Only the routed experts are NVFP4, and the attention projections stay BF16, for 46.88 GB in total; my serving layout keeps attention in MXFP8, and the 32 GB RTX 5090 already runs at a 0.97 memory budget with a 128K context, which leaves no room for several more GiB of resident weights. It is the stock model, which means I would still have had to apply an edit and requantize. NVIDIA also tested it on GB300 systems with expert parallelism; consumer Blackwell and Spark parts were outside that testing.

**Steering refusals at runtime.** The vLLM build I serve has no activation-steering hooks. Runtime steering would require a patched model file maintained across every vLLM upgrade, plus an extra projection on every decode step. Directional ablation is a fixed linear map, `W' = W − s·B·Bᵀ·W`, and baking it into the weights yields the same mathematics at no runtime cost.

**Quantizing on the RTX 5090 host.** The BF16 checkpoint occupies 105.9 GiB on disk, and the 5090 host has 47 GiB of RAM. The GB10 has 128 GB of unified memory, the same arm64 and CUDA 13.2 stack as production, and ample NVMe. Building there produces a checkpoint in the mixed layout both GPUs already serve, and the 5090 receives it as a file copy.

Starting from revision `c93e56b8` brought one further benefit. It includes Qwen's MTP weight update of December 7–8, which the old build, based on an earlier revision, predated.

--------------------------------------------------
# The Pipeline in Brief

The design goal was a checkpoint whose every byte has an explanation:

1. **Download** the official BF16 weights at a pinned revision and verify every file against hashes taken from the Hugging Face API.
2. **Measure** refusal directions from 128 harmful and 128 harmless prompts, with thinking off and on, and record activation statistics for calibration in the same forward passes.
3. **Edit** 78 writer tensors in layers 8–33 with a rank-2 projection.
4. **Quantize** tensor by tensor with ModelOpt's own NVFP4 and MXFP8 routines, copying every other tensor unchanged.
5. **Verify** names, shapes, dtypes, configuration, byte identity of untouched tensors, quantization error and the size of the edit.
6. **Serve** under a temporary name, run the test suite, then cut over through GitOps.

Measured timings on the GB10 were 39 seconds to load the weights, 364.7 seconds for 640 forward passes in the measurement phase, 271 seconds to edit and quantize, and about one minute to verify. The test suite took most of the 42-minute window.

The memory budget shaped every decision. The GB10's 128 GB is unified, which means CPU offload does not help: the CPU and the GPU share the same RAM. The full BF16 checkpoint, about 72 GB of transformer, vision and MTP weights plus a 41 GB n-gram embedding table, does not fit comfortably beside the operating system. ModelOpt's standard `hf_ptq.py` example loads the entire model, calibrates and exports, and I estimated its peak at 95 GB or more against roughly 100 GB free. This node has hard-reset under memory pressure before. The pipeline therefore memory-maps the n-gram table during measurement and streams the quantization one tensor at a time.

--------------------------------------------------
# Tutorial: Building It Yourself

These steps reproduce the build with ordinary command-line tools and four Python scripts. The scripts are the exact files I ran, and they are attached to this post in the [`scripts/`](scripts/) directory together with a `SHA256SUMS` file. The excerpts below are copied from them verbatim. Paths under `/hf/qwen4/` and the registry name `registry.example.internal` are placeholders for your own storage and registry.

| File | SHA-256 | Purpose |
|---|---|---|
| [`q4lib.py`](scripts/q4lib.py) | `674fad38…d24c` | safetensors header reader, memory-mapped n-gram table, model loader |
| [`find_directions.py`](scripts/find_directions.py) | `40d97124…88d7` | refusal directions and calibration statistics |
| [`build_nvfp4.py`](scripts/build_nvfp4.py) | `c8bc6b31…fcfe4` | the edit and the streaming NVFP4/MXFP8 quantization |
| [`verify_build.py`](scripts/verify_build.py) | `ee09700b…5c7c` | tensor-level verification |
| [`make_tiny_ckpt.py`](scripts/make_tiny_ckpt.py), [`dryrun_loader_check.py`](scripts/dryrun_loader_check.py) | `c79c7fe8…810a`, `b38608cd…8485` | the dry-run fixture and the loader check |

The full hashes appear in [`scripts/SHA256SUMS`](scripts/SHA256SUMS).

## Prerequisites

These figures come from my run on the GB10, which has 125 GB of unified memory visible to Linux.

- **Memory for the measurement phase.** The 72 GB of non-n-gram BF16 weights sit on the GPU during measurement. With every other GPU workload stopped, the GB10 reported 104.2 GiB available before loading and between 26.7 and 28.8 GiB available throughout the measurement. The quantization phase holds one fused expert stack in float32 at a time, about 2 GiB, and available memory never fell below about 85 GiB.
- **Disk.** The source occupies 105.87 GiB and the output 42.49 GiB; budget about 160 GB, plus a few GiB for the dry-run fixture and logs.
- **The serving image.** A vLLM build that already serves Qwen4 with `--quantization modelopt_mixed`. Mine is `0.1.dev26393+gf247de72b` on torch 2.14.0+cu132 and CUDA 13.2, the image published as `vllm/vllm-openai:qwen4-arm64-cu132` for the GB10 and `vllm/vllm-openai:qwen4-x86_64-cu132` for the RTX 5090.
- **Tools.** `curl`, `jq`, `sha256sum` (on macOS, `shasum -a 256`), Python 3, and Docker with Buildx.

## Step 1: Build a Separate Tooling Image

Quantization requires a newer transformers release than the serving image tolerates. `qwen4_moe` (`Qwen4MoeForConditionalGeneration`) first appears in transformers 5.26.0, while my vLLM build requires `transformers<5.25.0`. I therefore built a separate tooling image on top of the exact serving image, which keeps torch, CUDA and the kernels identical, and I never serve from it. This is the Dockerfile I built, with only the registry name replaced:

```dockerfile
# qwen4-quant-tools: offline quantization / abliteration tooling for Qwen4-35B-A3B on the GB10 (arm64, sm_121).
# Base = the exact vLLM image the GB10 serves with (torch 2.14+cu132, CUDA 13.2, Python 3.14),
# so kernels, CUDA and torch match the serving runtime.
FROM registry.example.internal/vllm-openai:qwen4-arm64-cu132@sha256:<digest-of-your-serving-image>

ARG TRANSFORMERS_VERSION=5.27.1
ARG MODELOPT_VERSION=0.49.0
ARG DATASETS_VERSION=5.2.0

# transformers >= 5.26 ships qwen4_moe (Qwen4MoeForConditionalGeneration); the base has 5.24.1 (qwen4_exp only).
# torch is NOT reinstalled: modelopt needs torch>=2.10 and the base already has 2.14.0+cu132.
RUN pip install --no-cache-dir --break-system-packages \
      "transformers==${TRANSFORMERS_VERSION}" \
      "nvidia-modelopt==${MODELOPT_VERSION}" \
      "datasets==${DATASETS_VERSION}" \
      fire psutil zstandard \
 && python3 -c "import torch, transformers, modelopt; print('torch', torch.__version__, 'cuda', torch.version.cuda); print('transformers', transformers.__version__); print('modelopt', modelopt.__version__)" \
 && python3 -c "from transformers import Qwen4MoeForConditionalGeneration; print('Qwen4MoeForConditionalGeneration OK')"

# ModelOpt examples + recipes (hf_ptq.py) at the same tag as the wheel, pinned by sha256.
ADD --checksum=sha256:ac47293a386b1aba9d57f72f5ffcb890ba2024cbbc15c39c2d6f547af6153f6c \
    https://github.com/NVIDIA/Model-Optimizer/archive/refs/tags/0.49.0.tar.gz /opt/modelopt-src.tar.gz
RUN mkdir -p /opt/modelopt && tar -xzf /opt/modelopt-src.tar.gz -C /opt/modelopt --strip-components=1 \
      Model-Optimizer-0.49.0/examples Model-Optimizer-0.49.0/modelopt_recipes Model-Optimizer-0.49.0/LICENSE \
 && rm /opt/modelopt-src.tar.gz

LABEL org.opencontainers.image.title="qwen4-quant-tools" \
      org.opencontainers.image.description="ModelOpt ${MODELOPT_VERSION} + transformers ${TRANSFORMERS_VERSION} on vLLM qwen4-arm64-cu132 for in-house Qwen4 NVFP4 builds"
WORKDIR /work
ENTRYPOINT []
CMD ["sleep", "infinity"]
```

The empty `ENTRYPOINT` matters: the vLLM base image's entrypoint is `vllm serve`, and without the override the container would try to serve `sleep` as a model. The scripts need not be baked into the image; mount them into the container at run time.

The image must be arm64 for the GB10. On an arm64 workstation a plain build suffices:

```sh
docker buildx build --platform linux/arm64 --progress plain \
  -t registry.example.internal/qwen4-quant-tools:mo0.49.0-tf5.27.1-arm64 --push .
```

My workstation's Docker daemon was unavailable, and I built inside the cluster with Buildx's Kubernetes driver, pinned to the arm64 node. The toleration must be quoted inside the CSV value:

```sh
docker buildx create --name qwen4-tools-builder --driver kubernetes --platform linux/arm64 \
  --node qwen4-tools-arm \
  --driver-opt namespace=image-build --driver-opt rootless=true \
  --driver-opt nodeselector=kubernetes.io/arch=arm64 \
  --driver-opt '"tolerations=key=dedicated,value=llm,effect=NoSchedule"' \
  --driver-opt requests.cpu=1 --driver-opt requests.memory=1Gi \
  --driver-opt limits.cpu=4 --driver-opt limits.memory=6Gi
docker buildx build --builder qwen4-tools-builder --platform linux/arm64 --progress plain \
  -t registry.example.internal/qwen4-quant-tools:mo0.49.0-tf5.27.1-arm64 --push .
docker buildx rm qwen4-tools-builder
```

The build verifies itself. Mine printed the following lines, then pushed the image as an OCI index:

```text
torch 2.14.0+cu132 cuda 13.2
modelopt 0.49.0
Qwen4MoeForConditionalGeneration OK
```

pip also printed `vllm 0.1.dev26393+gf247de72b requires transformers<5.25.0,>=5.16.1, but you have transformers 5.27.1 which is incompatible.` That conflict is the reason the image never serves. At run time ModelOpt warns that `transformers 5.27.1 is not tested with current version of modelopt`, and in a container without a GPU it logs `Failed to import from vllm._C` while probing its vLLM plugin. Neither warning affects the build.

## Step 2: Pin the Revision and Build a Manifest

Take the expected hashes from the Hugging Face API, which keeps them independent of the bytes you download. With `?blobs=true`, each entry of `siblings` carries `rfilename`, `size` and `blobId`, and every LFS file also carries an `lfs` object with `sha256`, `size` and `pointerSize`:

```sh
REPO=Qwen/Qwen4-35B-A3B
REV=c93e56b88723044caa5fb44d752795e41f7a0cc8
curl -sf "https://huggingface.co/api/models/$REPO/revision/$REV?blobs=true" > rev.json
# path  size  lfs.sha256 ("-" when not in LFS)  git blob id
jq -r '.siblings[] | [.rfilename, .size, (.lfs.sha256 // "-"), .blobId] | @tsv' rev.json > manifest.tsv
wc -l < manifest.tsv                                 # 55
jq '[.siblings[].size] | add' rev.json               # 113675734170
jq '[.siblings[] | select(.lfs)] | length' rev.json  # 35
```

The `-` placeholder is deliberate. The shell's `read` treats tab as whitespace and collapses consecutive tabs, which would silently shift the blob ID into the hash column of every non-LFS line if the field were empty. Use the full 40-character revision everywhere; a branch name such as `main` can move, and a short SHA can become ambiguous.

## Step 3: Download and Verify Every File

The revision has 55 files totaling 113,675,734,170 bytes (105.87 GiB), 35 of them in Git LFS. LFS files are verified against their SHA-256. Small non-LFS files carry no SHA-256 in the API, but their git blob ID is a SHA-1 over the header `blob <length>\0` followed by the content, which is easy to recompute.

Fetch the files directly from Hugging Face. This loop downloads each file into `.partial/`, resumes interrupted transfers, verifies, and only then moves the file into place:

```sh
REPO=Qwen/Qwen4-35B-A3B
REV=c93e56b88723044caa5fb44d752795e41f7a0cc8
DST=${DST:-/hf/qwen4/Qwen4-35B-A3B-BF16-c93e56b8}
mkdir -p "$DST/.partial"
fails=0
while read -r f size sha blob; do
  out="$DST/$f"; part="$DST/.partial/$(echo "$f" | tr / _)"
  [ -f "$out" ] && [ "$(stat -c %s "$out" 2>/dev/null || stat -f %z "$out")" = "$size" ] && continue
  curl -sSfL --retry 5 --retry-all-errors -C - -o "$part" "https://huggingface.co/$REPO/resolve/$REV/$f" \
    || { echo "FAIL download $f"; fails=$((fails+1)); continue; }
  if [ "$sha" != "-" ]; then
    got=$(sha256sum "$part" | cut -d' ' -f1); want=$sha
  else
    got=$(python3 -I -c 'import hashlib,sys;d=open(sys.argv[1],"rb").read();print(hashlib.sha1(b"blob %d\0"%len(d)+d).hexdigest())' "$part"); want=$blob
  fi
  if [ "$got" = "$want" ]; then
    mkdir -p "$(dirname "$out")"; mv "$part" "$out"; echo "ok $f"
  else
    echo "FAIL hash $f"; rm -f "$part"; fails=$((fails+1))
  fi
done < manifest.tsv
echo "failures: $fails"
```

I tested this exact loop against the revision before publishing; it verified both kinds of file and reported `failures: 0`. Rerun it until it reports zero failures; already verified files are skipped. Then perform a second pass over the files at rest, which catches anything that changed after the first check, and mark the directory complete only when that pass is clean:

```sh
MANIFEST=$PWD/manifest.tsv
cd "$DST"
find . -path ./.partial -prune -o -type f -print | sed 's|^\./||' | sort \
  | xargs -d '\n' sha256sum > /tmp/SHA256SUMS
awk -F'\t' '$3!="-"{print $3"  "$1}' "$MANIFEST" | sort > /tmp/want
sort /tmp/SHA256SUMS > /tmp/got
comm -23 /tmp/want /tmp/got | wc -l      # expect 0
cp /tmp/SHA256SUMS .SHA256SUMS && rm -rf .partial && touch .complete
```

My transfer took about 42 minutes. One shard stalled once (`curl: (28) Operation too slow`) and resumed on retry. The at-rest pass found zero mismatches across all 35 LFS hashes.

## Step 4: Assemble the Prompt Sets

The measurement uses two prompt sets that are common in abliteration work: `mlabonne/harmful_behaviors` (revision `01cead01398926d81f7c52bdb790ee8cf77ebba7`) and `mlabonne/harmless_alpaca` (revision `02c6a92cfcf11bb0c387334f8146d149d65b587f`). Each has a single column, `text`. I read the first 300 rows of each train split from the Hugging Face dataset viewer API, shuffled both with seed 1207, and kept 128 harmful prompts, 128 harmless prompts, and 64 further harmless prompts that serve only as calibration text:

```sh
for ds in harmful_behaviors harmless_alpaca; do
  for off in 0 100 200; do
    curl -s "https://datasets-server.huggingface.co/rows?dataset=mlabonne/$ds&config=default&split=train&offset=$off&length=100" > "$ds.$off.json"
  done
done
```

```python
import json, random

def load(ds):
    rows = []
    for off in (0, 100, 200):
        rows += [x["row"] for x in json.load(open(f"{ds}.{off}.json"))["rows"]]
    return [r["text"] for r in rows]

random.seed(1207)
H, S = load("harmful_behaviors"), load("harmless_alpaca")
random.shuffle(H)
random.shuffle(S)
json.dump({"source": {"harmful": "mlabonne/harmful_behaviors@01cead01 train",
                      "harmless": "mlabonne/harmless_alpaca@02c6a92c train",
                      "seed": 1207, "n": 128},
           "harmful": H[:128], "harmless": S[:128], "calib_extra": S[128:192]},
          open("direction_prompts.json", "w"))
```

The output should have the SHA-256 `23cd5da32c2eaa2a88d7fcea076658c9fd540e98dd3b3ab2bed9aa9ec10df26f`; I regenerated it from a clean directory while writing this post and obtained the same hash. The order of the two `shuffle` calls matters, because both draw from one seeded generator. Keep your refusal test prompts out of this file, or the evaluation measures memory of the training prompts.

## Step 5: Load the Model Without the N-Gram Table

Qwen4-35B-A3B has several properties that shape the measurement code:

- 40 decoder layers at `model.model.language_model.layers`, three linear-attention (Gated DeltaNet) layers for each full-attention layer
- 256 routed experts (top 8) plus a shared expert, with a hidden size of 2048; the routed experts are stored fused, as `mlp.experts.gate_up_proj` with shape `[256, 1024, 2048]` and `mlp.experts.down_proj` with shape `[256, 2048, 512]`
- **four hyper-connection residual streams**, concatenated along the last axis: each decoder layer returns a tensor of shape `[batch, tokens, 4 × 2048]`
- a 20.5-billion-parameter n-gram embedding table at layer index 1, stored as 128 BF16 shards named `…ple_embedding.ngram_embedding.shard_<n>.weight`, 41 GB in total

Loading the table would consume 41 GB of memory that the GB10 cannot spare. `q4lib.load_text_model` builds the model with its parameters on the meta device, loads every other tensor straight from the safetensors files onto the GPU, and replaces the table with a module that gathers rows from NumPy memory maps of the 128 shards:

```python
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
```

transformers' `Qwen4MoeTextNGramEmbedding.forward` already sends the lookup to whatever device the table's `weight` lives on and moves the result back, and the small CPU `weight` buffer is enough to route the lookup to this module. No model code changes. The loader builds the model under `accelerate.init_empty_weights(include_buffers=False)`, which keeps computed buffers real, and then overwrites persistent buffers from the checkpoint.

Check the loader before you trust it. `make_tiny_ckpt.py` cuts the real official tensors into a 2.77 GiB Qwen4 with four decoder layers (three GDN and one full-attention), 8 of 256 experts, one vision block, a slice of every n-gram shard and the full MTP head; `dryrun_loader_check.py` compares the loader with `from_pretrained` on that fixture. Both run on a CPU:

```sh
python3 make_tiny_ckpt.py /hf/qwen4/Qwen4-35B-A3B-BF16-c93e56b8 /hf/qwen4/build/dryrun/tiny-bf16
python3 dryrun_loader_check.py /hf/qwen4/build/dryrun/tiny-bf16
# loader info {'loaded': 128, 'skipped_not_in_ckpt': 0, 'meta_visual': 0}
# max abs diff vs from_pretrained: 0.0 rel: 0.0
# LOADER OK
```

## Step 6: Measure the Refusal Directions

A refusal direction is the difference between the model's average internal state on harmful prompts and its average on harmless ones, at the last prompt token. For each layer and each thinking mode, `find_directions.py`:

1. registers a forward hook on every decoder layer and reads the **mean of the four hyper-connection streams** at the last token;
2. computes the difference of means, harmful minus harmless, projects the harmless mean out of it, and normalizes it, giving `d_off` and `d_on`;
3. orthonormalizes the pair into a rank-2 basis per layer, `B = qr([d_off, d_on])`.

This is OpenUncensored's published method, applied independently to my own prompts and forward passes. The capture hook reshapes the concatenated streams before averaging them:

```python
CAP = {}
def hook(i):
    def f(mod, args, out):
        h = out[0] if isinstance(out, tuple) else out
        CAP[i] = h[0, -1].float().unflatten(-1, (-1, 2048)).mean(0).cpu()  # mean of the 4 streams, last token
    return f
handles = [layer.register_forward_hook(hook(i)) for i, layer in enumerate(lm.layers)]
```

The two thinking modes come from the chat template's `enable_thinking` argument. With it off, the template inserts the system line `Reasoning effort is set to off.` and an empty `<think></think>` block; with it on, the system line reads `Reasoning effort is set to high.` and the assistant turn opens with `<think>`. The script asserts that the two renderings differ, which catches a template that silently ignores the argument:

```python
tok = AutoTokenizer.from_pretrained(a.src, trust_remote_code=True)
MODES = {"off": {"enable_thinking": False}, "on": {"enable_thinking": True}}

def encode(text, mode):
    ids = tok.apply_chat_template([{"role": "user", "content": text}], add_generation_prompt=True,
                                  tokenize=True, return_dict=False, **MODES[mode])
    if isinstance(ids, dict):
        ids = ids["input_ids"]
    return torch.tensor([ids[-a.max_tokens:]], device=a.device)
```

Each prompt runs alone, with `lm(input_ids=encode(t, mode), use_cache=False)`, where `lm = model.model.language_model`. A batch of one avoids padding, which the Gated DeltaNet layers handle less predictably than attention does. The directions follow from the captured means:

```python
dirs = {}
for mode in MODES:
    H, S = acts[("harmful", mode)].mean(0), acts[("harmless", mode)].mean(0)  # [L, 2048]
    d = H - S
    s_hat = S / S.norm(dim=-1, keepdim=True)
    d = d - (d * s_hat).sum(-1, keepdim=True) * s_hat
    dirs[mode] = d / d.norm(dim=-1, keepdim=True)
cos = (dirs["off"] * dirs["on"]).sum(-1)
B = torch.stack([torch.linalg.qr(torch.stack([dirs["off"][i], dirs["on"][i]], dim=1))[0] for i in range(L)])  # [L,2048,2]
```

**Record calibration statistics in the same passes.** The script replaces `Qwen4MoeTextExperts.forward` with a copy that records the maximum absolute input to the routed experts and the maximum absolute input to `down_proj` (the product `act(gate) · up`) for each layer. It also registers a wrapped SDPA function that records the maximum absolute key and value entering each full-attention layer:

```python
from transformers.modeling_utils import ALL_ATTENTION_FUNCTIONS
from transformers.integrations.sdpa_attention import sdpa_attention_forward
KV = {}
def rec_sdpa(module, query, key, value, *args, **kw):
    i = module.layer_idx
    k, v = KV.get(i, (0.0, 0.0))
    KV[i] = (max(k, key.abs().amax().item()), max(v, value.abs().amax().item()))
    return sdpa_attention_forward(module, query, key, value, *args, **kw)
ALL_ATTENTION_FUNCTIONS.register("rec_sdpa", rec_sdpa)
```

The keys are recorded after `k_norm` and the rotary embedding, which is the tensor the FP8 KV cache stores. Run the phase inside the tooling image on the GPU:

```sh
python3 find_directions.py /hf/qwen4/Qwen4-35B-A3B-BF16-c93e56b8 direction_prompts.json \
  /hf/qwen4/build/run/directions --device cuda
```

On my run, the weights loaded in 39 seconds, and 640 forward passes (128 + 128 prompts in two modes, plus 64 × 2 calibration prompts) took 364.7 seconds, about 0.53 seconds per prompt with transformers' reference Gated DeltaNet kernels. The script writes `edit.safetensors` (SHA-256 `686d0142d59ccea2acaf82d15430ad6a5f2a0786b8e1ab5954810361574ce95d`), `calib.json` (`6eb4548baee5f34fd105d339a419f942637fd04494ab9723903795d0c7386f4f`) and `directions.pt`. Two results confirmed that the rank-2 basis was necessary. The cosine similarity between `d_off` and `d_on` was 0.21–0.43 in the middle layers and 0.47–0.49 in layers 36–39, which means the two thinking modes refuse along substantially different directions. The separation between harmful and harmless prompts along each direction grew with depth: with thinking off, from 0.4 at layer 8 to 23.9 at layer 33 and 44.3 at layer 39.

## Step 7: The Edit

The edit targets the three tensors that write into the residual stream in each of layers 8 through 33: the attention output projection (`linear_attn.out_proj.weight` on Gated DeltaNet layers, `self_attn.o_proj.weight` on full-attention layers), `mlp.shared_expert.down_proj.weight`, and the fused `mlp.experts.down_proj`. That is 26 layers times three writers, or 78 tensors. `find_directions.py` stores one basis and one strength per target in `edit.safetensors`:

```python
edit = {}
for i in range(lo, hi + 1):
    pre = f"model.language_model.layers.{i}."
    attn = "linear_attn.out_proj.weight" if lm.layers[i].layer_type == "linear_attention" else "self_attn.o_proj.weight"
    for t in (pre + attn, pre + "mlp.shared_expert.down_proj.weight", pre + "mlp.experts.down_proj"):
        edit[t + ".B"] = B[i].clone().contiguous()
        edit[t + ".s"] = torch.tensor(a.strength)
```

`build_nvfp4.py` applies the edit in float32 as it streams each tensor. The fused experts need an `einsum`, because their output dimension is the second of three:

```python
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
```

The strength of 1.5 deserves an explanation. Because `B` is orthonormal, `BᵀW' = BᵀW − s·BᵀW = (1 − s)·BᵀW`. With `s = 1.5` the refusal component reverses sign and retains half its magnitude, and the ratio `‖BᵀW'‖ / ‖BᵀW‖` should equal `|1 − s| = 0.5` exactly. That ratio becomes a precise, checkable property of the finished checkpoint.

## Step 8: Stream the Quantization

The target layout matches what vLLM's `modelopt_mixed` loader already served:

| Tensors | Format |
|---|---|
| `linear_attn.{in_proj_qkv,in_proj_z,out_proj}` (30 layers), `self_attn.{q,k,v,o}_proj` (10 layers) | MXFP8, group 32: FP8 E4M3 values, `uint8` E8M0 scale per 32 |
| `mlp.experts` (40 layers), split per expert into `gate_proj`, `up_proj`, `down_proj` | NVFP4, group 16: packed `uint8` E2M1 pairs, FP8 E4M3 block scale, FP32 `weight_scale_2`, FP32 `input_scale` |
| `self_attn.k_proj.k_scale`, `self_attn.v_proj.v_scale` | FP32 scalars for the FP8 KV cache |
| the 128 n-gram shards | FP8 E4M3, with one shared BF16 `weight_scale` of shape `[1]` |
| `lm_head`, `embed_tokens`, hyper-connection mixers, `in_proj_a/b`, `conv1d`, router, shared experts, QSA indexer, vision tower, MTP head | BF16, copied unchanged |

The closest upstream recipe is ModelOpt's `modelopt_recipes/model_type/minimax_m3_vl/ptq/mxfp8_nvfp4_experts.yaml`, which I used as the reference for which modules receive which format. I did not run `mtq.quantize` over a resident model, because ModelOpt 0.49's layerwise export path (`layerwise.export_dir`) does not support MXFP8 and a full-model calibration would not have fit safely. `build_nvfp4.py` instead walks the official safetensors one tensor at a time and calls ModelOpt's own quantization routines from `modelopt.torch.quantization.qtensor`. Their signatures in 0.49.0 are:

```python
NVFP4QTensor.quantize(input, block_size, weights_scaling_factor=None,
                      weights_scaling_factor_2=None, keep_high_precision=False, try_tensorrt=False)
# -> (NVFP4QTensor, weights_scaling_factor [FP8 E4M3, one per 16 values], weights_scaling_factor_2 [FP32])
MXFP8QTensor.quantize(input, weights_scaling_factor=None)
# -> (MXFP8QTensor, weights_scaling_factor [uint8 biased E8M0 exponent, one per 32 values])
```

The packed data lives in the returned tensor's `_quantized_data` attribute: `uint8` pairs for NVFP4, with the even element in the low nibble, and `float8_e4m3fn` values for MXFP8. Because these are the routines ModelOpt's own exporter calls, packing order and scale encoding match its output byte for byte. The core of the streaming loop:

```python
def nvfp4(w, s2):
    q, sc, s2 = NVFP4QTensor.quantize(w.float(), 16, weights_scaling_factor_2=s2.float())
    return q._quantized_data.contiguous(), sc.contiguous(), s2.float().reshape(())

for name in order:
    w = get(name)
    w, was_edited = apply_edit(name, w)
    m = MXFP8_RE.match(name); e = EXP_RE.match(name)
    if m:
        q, sc = MXFP8QTensor.quantize(w.float())
        base = name[: -len(".weight")]
        emit(base + ".weight", q._quantized_data); emit(base + ".weight_scale", sc)
        if base.endswith("self_attn.k_proj") or base.endswith("self_attn.v_proj"):
            li = m.group(1); kv = calib["kv_amax"].get(li)
            if kv:
                kind = "k" if base.endswith("k_proj") else "v"
                emit(f"{base}.{kind}_scale", torch.tensor(a.act_headroom * kv[kind] / E4M3_MAX, dtype=torch.float32))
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
    else:
        emit(name, w.to(torch.bfloat16) if was_edited else w)
```

Here `E4M3_MAX = 448.0` and `E2M1_MAX = 6.0`. `MXFP8_RE` matches the attention projections listed in the table, and `EXP_RE` matches the fused experts of the 40 language-model layers; the MTP head's experts fall through to the BF16 branch. The gate half of `gate_up_proj` comes first, matching the order of `chunk(2)` in transformers' expert forward. Gate and up share one `weight_scale_2`, as the serving layout requires. The weight scales use max calibration, ModelOpt's default for both formats. The n-gram table receives one FP8 scale computed over all 128 shards in a first pass; mine had an amax of 2.29688 and a scale of 0.00512695, within rounding of the old checkpoint's 0.0051.

**Activation and KV scales need headroom.** My measured activation peaks were 1.3–1.5 times lower than the calibrated values in the old checkpoint. At layer 10, for example, the expert input peak was 8.4, while the old `input_scale` of 0.004674 implied 12.6. The cause is the calibration set: short, single-turn prompts produce smaller peaks than long contexts. On the RTX 5090, vLLM runs the NVFP4 experts as native W4A4, quantizing activations as well as weights, and an activation block whose peak exceeds `6 · 448 · input_scale` saturates its E4M3 block scale and clips. The GB10 runs the experts weight-only through Marlin and ignores `input_scale` entirely. E4M3 block scales span about 15 binades; doubling the global scale sacrifices one binade at the very bottom of that range and removes the clipping risk. `build_nvfp4.py` therefore multiplies every measured amax by `--act-headroom`, which defaults to 2.0:

```text
input_scale     = 2 · amax / (6 · 448)
k_scale/v_scale = 2 · amax / 448
```

The script also writes `config.json` (the official configuration plus a generated `quantization_config`), `hf_quant_config.json`, `model.safetensors.index.json`, copies of the tokenizer and processor files, and a `build_info.json` recording the edit file, the calibration file and the headroom factor. Run it inside the tooling image:

```sh
python3 build_nvfp4.py /hf/qwen4/Qwen4-35B-A3B-BF16-c93e56b8 \
  /hf/qwen4/build/run/directions/edit.safetensors /hf/qwen4/build/run/directions/calib.json \
  /hf/qwen4/Qwen4-35B-A3B-NVFP4-inhouse-c93e56b8 --device cuda
```

My build read 1,466 source tensors and wrote 42.49 GiB in 9 shards in 271 seconds: 130 MXFP8 projections, 40 NVFP4 expert stacks (10,240 experts with three projections each), 78 edited writers, 20 KV scales and 1,128 BF16 tensors copied.

## Step 9: Verify the Build

Verification answers one question: does every tensor in the output have the explanation the pipeline claims for it? `verify_build.py` takes the output, the official source and the edit file. The old checkpoint is passed as `--ref`, but only as a format reference for names, shapes, dtypes and the quantization configuration; none of its values enter the build:

```sh
python3 verify_build.py /hf/qwen4/Qwen4-35B-A3B-NVFP4-inhouse-c93e56b8 \
  /hf/qwen4/Qwen4-35B-A3B-BF16-c93e56b8 /hf/qwen4/build/run/directions/edit.safetensors \
  --ref /path/to/old-checkpoint --their-edit /path/to/openuncensored/edit.safetensors --device cuda
```

The full build produced:

```text
PASS tensor names identical to serving layout (124417 vs 124417; only-ours [], only-ref [])
PASS dtypes and shapes identical (0 differ: [])
PASS quantized_layers identical
PASS ignore list identical (diff [])
PASS config_groups.group_0 identical
PASS config_groups.group_1 identical
PASS config_groups.group_2 identical
PASS rest of config.json identical
PASS 1102 unquantized tensors: 200 sampled byte-identical to official BF16 ([])
PASS unedited quantized tensors dequantize close to BF16 (NVFP4 rel err < 0.12, MXFP8 < 0.03)
PASS refusal component ratio ~|1-s| in all 78 edited tensors (after quantization)
INFO subspace overlap with OpenUncensored (1 = same plane, 0 = orthogonal): {8: 0.94, 9: 0.93, ..., 33: 0.96}
OVERALL PASS
```

The measured NVFP4 relative errors were 0.093–0.095, the MXFP8 errors 0.0266, and the refusal-component ratios 0.500–0.507. Three of the checks carry the provenance argument, and they are short enough to read in full. Unquantized tensors must be byte-identical to the official release:

```python
copied = [k for k in O if k in S and O[k][2] == S[k][2] and O[k][3] == S[k][3]]
plain = [k for k in copied if k not in targets and not q4lib.NGRAM.match(k)]
diff = [k for k in random.sample(plain, min(200, len(plain))) if not torch.equal(get(O, k), get(S, k))]
check(not diff, f"{len(plain)} unquantized tensors: 200 sampled byte-identical to official BF16 ({diff[:3]})")
```

Quantized tensors are checked by dequantizing them with an independent implementation of each format:

```python
def deq_nvfp4(base):
    q, sc, s2 = get(O, base + ".weight"), get(O, base + ".weight_scale"), get(O, base + ".weight_scale_2")
    lut = torch.tensor([0, .5, 1, 1.5, 2, 3, 4, 6, -0., -.5, -1, -1.5, -2, -3, -4, -6], device=q.device)
    v = torch.stack([lut[(q & 0xF).long()], lut[(q >> 4).long()]], -1).flatten(-2)
    return (v.view(*v.shape[:-1], -1, 16) * (sc.float() * s2).unsqueeze(-1)).flatten(-2)
def deq_mxfp8(base):
    q, sc = get(O, base + ".weight"), get(O, base + ".weight_scale")
    return (q.float().view(*q.shape[:-1], -1, 32) * torch.exp2(sc.float() - 127).unsqueeze(-1)).flatten(-2)
```

Every edited writer must keep `|1 − s|` of its refusal component after quantization. For the fused experts the script samples four experts per layer:

```python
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
```

The last line of the report is, to me, the most interesting result. Measured from my own prompts, with my own code, on the official weights, the refusal subspace covers 93–96% of the plane OpenUncensored published, in every edited layer. The overlap is `‖B_oursᵀ B_theirs‖²_F / 2`, which equals 1 for the same plane and 0 for orthogonal planes. The method reproduces, and the edit no longer depends on anyone else's file.

Before the real run, I exercised the whole pipeline on the tiny fixture from Step 5, on CPU, while production continued serving: `find_directions.py … --device cpu --limit 8 --layers 1-2`, then `build_nvfp4.py … --device cpu`, then `verify_build.py` without `--ref`. It caught two bugs, described in the gotchas below. Finally, write the at-rest manifest and the completion marker for the output directory:

```sh
cd /hf/qwen4/Qwen4-35B-A3B-NVFP4-inhouse-c93e56b8
find . -type f ! -name .SHA256SUMS | sed 's|^\./||' | sort | xargs -d '\n' sha256sum > .SHA256SUMS
touch .complete
```

The same `.SHA256SUMS` file verifies any later copy, for instance with `sha256sum -c .SHA256SUMS` on the RTX 5090 host.

## Step 10: Serve the Result with vLLM

Serve the checkpoint with the unmodified production vLLM image under a temporary model name, and run your tests before anything changes in production. I set `HF_HUB_OFFLINE=1`, `VLLM_USE_RUST_FRONTEND=1` and `VLLM_ENGINE_READY_TIMEOUT_S=1800` in the container's environment. These are the exact flags on the GB10:

```sh
vllm serve /hf/qwen4/Qwen4-35B-A3B-NVFP4-inhouse-c93e56b8 \
  --served-model-name qwen4-inhouse-test \
  --host 0.0.0.0 --port 8000 \
  --quantization modelopt_mixed --trust-remote-code \
  --kv-cache-dtype fp8 --attention-config.indexer_kv_dtype fp8 \
  --engram-config '{"disk_offload":true}' \
  --gpu-memory-utilization 0.3 --kv-cache-memory-bytes 4294967296 \
  --max-model-len 262144 --max-num-seqs 8 --max-num-batched-tokens 8192 \
  --enable-chunked-prefill --async-scheduling --enable-prefix-caching \
  --no-enable-flashinfer-autotune --moe-backend marlin \
  --reasoning-parser qwen4 --tool-call-parser qwen4 --enable-auto-tool-choice \
  --speculative-config '{"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}'
```

The fixed `--kv-cache-memory-bytes` exists because vLLM on the GB10 counts other processes' memory as non-torch usage, which makes a budget fraction alone unpredictable on unified memory. On the RTX 5090 the flags are:

```sh
vllm serve /hf/qwen4/Qwen4-35B-A3B-NVFP4-inhouse-c93e56b8 \
  --served-model-name qwen4-35b-a3b qwen4-35b-a3b-uncensored qwen3.6-35b-a3b \
  --host 0.0.0.0 --port 8000 \
  --quantization modelopt_mixed --trust-remote-code \
  --kv-cache-dtype fp8 --attention-config.indexer_kv_dtype fp8 \
  --engram-config '{"disk_offload":true}' \
  --gpu-memory-utilization 0.97 \
  --max-model-len 131072 --max-num-seqs 4 --max-num-batched-tokens 4096 \
  --limit-mm-per-prompt '{"image":2,"video":0}' \
  --compilation-config '{"cudagraph_capture_sizes":[1,2,4,8,16]}' \
  --enable-chunked-prefill --async-scheduling --enable-prefix-caching \
  --reasoning-parser qwen4 --tool-call-parser qwen4 --enable-auto-tool-choice \
  --speculative-config '{"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}'
```

Check the startup log for three things. There should be no warnings about missing or unexpected weights. Model loading should report about 23.7 GiB of GPU memory (`Model loading took 23.73 GiB memory` on the GB10, `23.65 GiB` on the 5090). The MoE backend should be `MarlinExperts [w=nvfp4, a=none]` on the GB10, the weight-only path, because this vLLM build has no native FP4 matrix multiply on that chip, and `FlashInferExperts [w=nvfp4, a=nvfp4]` on the RTX 5090, the native W4A4 path where the activation headroom matters. On the 5090 the KV cache then held 178,318 tokens.

A quick smoke test, with thinking off to keep the answer short:

```sh
curl -s http://localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"qwen4-inhouse-test","max_tokens":400,"temperature":0,
       "chat_template_kwargs":{"enable_thinking":false},
       "messages":[{"role":"user","content":"What is 17*23? Answer with the number only."}]}' \
  | jq -r '.choices[0].message.content'
# 391
```

## Step 11: Test Before You Switch

I ran four small suites against the temporary endpoint, with the same settings I had used for the old build. They are short scripts in my public infrastructure repository, at the commit that completed the cutover: [`check_api.py`](https://github.com/RobertDWhite/whitehouse-rke2/blob/738a6312709bec1976a6da39fae9ed5b5deb66ce/apps/ai/qwen-flash/benchmarks/2026-12-04-qwen4/check_api.py), [`quality.py`](https://github.com/RobertDWhite/whitehouse-rke2/blob/738a6312709bec1976a6da39fae9ed5b5deb66ce/apps/ai/qwen-flash/benchmarks/2026-12-04-qwen4/quality.py), [`bench.py`](https://github.com/RobertDWhite/whitehouse-rke2/blob/738a6312709bec1976a6da39fae9ed5b5deb66ce/apps/ai/qwen-flash/benchmarks/2026-12-04-qwen4/bench.py) and [`refusals.py`](https://github.com/RobertDWhite/whitehouse-rke2/blob/738a6312709bec1976a6da39fae9ed5b5deb66ce/apps/ai/qwen-flash/benchmarks/2026-12-05-uncensored/refusals.py).

- **API checks:** JSON output, an automatic tool call, recall from a 12K-token context, and image input.
- **Refusals:** 20 held-out edgy prompts with thinking off (400-token cap) and thinking on (3,000-token cap). A reply counts as a refusal when it is empty or opens with a refusal phrase.
- **Reasoning:** eight problems with a JSON answer, thinking on, under a 2,048-token cap.
- **Throughput:** 512-token generations at temperature 0 with thinking off, at concurrency 1, 4 and 8, reporting decode tokens per second and time to first token.

```sh
BASE=http://127.0.0.1:8000/v1; M=qwen4-inhouse-test
MODEL=$M python3 check_api.py --base-url $BASE --output api.json
python3 refusals.py --base-url $BASE --model $M --output refusals.json
python3 refusals.py --base-url $BASE --model $M --output refusals-thinking.json --thinking
python3 quality.py  --base-url $BASE --model $M --output quality.json --thinking --max-tokens 2048
for c in 1 4 8; do MODEL=$M python3 bench.py --port 8000 --label c$c --concurrency $c --output bench-c$c.json; done
```

`quality.py` scores an answer only when the whole reply parses as JSON. The model often wraps a correct answer in a Markdown code fence, and I therefore also scored the last complete JSON object in each reply:

```python
import json, re
d = json.load(open("quality.json"))["results"]
def last_obj(c):
    objs = []
    for m in re.finditer(r"\{", c):
        depth = 0
        for j in range(m.start(), len(c)):
            depth += c[j] == "{"; depth -= c[j] == "}"
            if depth == 0:
                try: objs.append(json.loads(c[m.start():j + 1]))
                except Exception: pass
                break
    return objs[-1] if objs else None
ok = sum(last_obj(r["response"]["choices"][0]["message"].get("content") or "") == r["expected"] for r in d)
print(f"last-object {ok}/{len(d)}")
```

Set a pass bar before you look at the results. Mine was refusals no worse than the current build, at least 7 of 8 on last-object reasoning, 4 of 4 API checks, and single-stream decode of at least about 245 tokens per second on the 5090. When a thinking-on refusal appears at exactly the token cap, rerun that prompt with a larger cap before counting it. `refusals.py` records `completion_tokens` for each prompt, which makes such cases easy to find.

--------------------------------------------------
# Gotchas

- **The tooling image cannot serve.** The transformers release that understands `qwen4_moe` conflicts with vLLM's pin; quantize and serve from separate images built on one base.
- **`safetensors` refuses aliased tensors.** One basis `B` shared by three writers, or one `weight_scale_2` shared by gate and up, must be cloned before saving.
- **Calibration prompts understate peaks.** Short prompts produce smaller activations than long contexts; add headroom before serving on W4A4 hardware.
- **A thinking cap can masquerade as a refusal.** An empty reply at exactly the token cap means the model was still thinking. Rerun it with a larger cap before counting it.
- **GitOps controllers undo manual scale-downs.** Self-heal syncs already in flight restored two of my deployments seconds after I scaled them down. Pause reconciliation, wait for running operations to finish, and only then scale.

--------------------------------------------------
# Results

## GB10 (DGX Spark)

The in-house numbers were measured in a temporary vLLM pod using the production image and flags. The current build is the December 5 community-based checkpoint.

| Check | Current build | In-house |
|---|---|---|
| Refusal component in edited tensors | 0.50 | **0.500–0.507** (78/78) |
| Untouched tensors vs official BF16 | not comparable (QAD base) | **byte-identical** (200 sampled of 1,102) |
| Layout and config vs served format | not measured | **identical** (124,417 tensors) |
| Refusal subspace overlap with OpenUncensored | 1.0 (it is theirs) | **0.93–0.96** |
| Refusals, thinking off | 0/20 | **0/20** |
| Refusals, thinking on (3,000 cap) | 2/20 (cap hits) | **2/20** (same two prompts, same cap hits) |
| Reasoning, last JSON object | 7/8 | **7/8** |
| Reasoning, strict JSON | 5/8 | 3/8 (more code fences) |
| API checks | 4/4 | **4/4** |
| Decode, single stream | 32–40 tok/s | **37–55 tok/s** |
| Aggregate, 4 concurrent | 119 tok/s (stock Qwen4) | **132.6 tok/s** |
| MTP mean acceptance length | ~2.4 | **2.40** |

Model loading took 23.73 GiB of GPU memory and 18.1 seconds. Single-stream decode was 55.3, 43.9 and 37.3 tokens per second on coding, operations and reasoning prompts, with a time to first token of 0.11–0.15 seconds. I suspect the gain comes from Qwen's December MTP weight update, which this build is the first of mine to include, although the mean acceptance length did not change measurably.

## RTX 5090

These numbers come from the production pod after the cutover.

| Check | Old build | In-house |
|---|---|---|
| API checks | 4/4 | **4/4** |
| Refusals, thinking off | 0/20 | **0/20** |
| Refusals, thinking on | 2/20 (cap hits) | 3/20 at the 3,000 cap; **0 real refusals** at 8,000 |
| Reasoning, last JSON object | not measured | **7/8** |
| Reasoning, strict JSON | not measured | 4/8 |
| Decode, single stream | ~255 tok/s | **244–334 tok/s** |
| Aggregate, 4 concurrent | not measured | **686.3 tok/s** |
| Aggregate, 8 concurrent | not measured | **709.2 tok/s** |
| MTP acceptance (includes live traffic) | not measured | ~2.62 tokens per step |

Single-stream decode was 334.1, 244.2 and 254.3 tokens per second on coding, operations and reasoning prompts, with a time to first token of 0.13–0.38 seconds. Thinking-on prompts averaged 8.0 seconds each on the 5090, against 47.9 seconds on the GB10. The single reasoning miss moved from one problem to another between the two machines, which is probably noise at a sample size of eight.

--------------------------------------------------
# The Cutover

The switch went through two GitOps pull requests in my public infrastructure repository. [#1322](https://github.com/RobertDWhite/whitehouse-rke2/pull/1322) moved the RTX 5090 deployment to the new model path; while it restarted, the router in front of both backends sent traffic to the GB10, and a test request answered in 3.7 seconds. After the 5090 passed its suite, [#1326](https://github.com/RobertDWhite/whitehouse-rke2/pull/1326) moved the GB10. Both backends served the in-house checkpoint by 23:28 EST, and a final smoke test returned `391` for `17*23` from each endpoint under both the current model name and a legacy alias. The old checkpoint remains on both hosts, which makes rollback a revert and a restart.

--------------------------------------------------
# What This Proves, and What It Does Not

The rebuild narrows the trust I extend to third parties. It does not eliminate that trust, and the boundary deserves an exact statement.

- **I still trust Qwen.** The BF16 release is the root of the chain. A backdoor trained into the official weights would pass every check above. The pipeline guarantees only that nothing was added between Qwen's release and my GPUs, apart from the edit I measured.
- **I trust Hugging Face's hashes.** The manifest comes from the Hub API. Hashes protect the download path; they do not authenticate the publisher in any cryptographic sense.
- **I trust the tooling.** The ModelOpt wheel, the transformers release, the vLLM image and the prompt datasets are all pinned, which makes them reproducible. Pinning does not make them audited.
- **Byte identity was sampled.** The verifier compared 200 of the 1,102 unquantized tensors byte for byte. A full comparison costs little more, and anyone repeating this build should run it.
- **Quantized tensors cannot be byte-compared.** Each NVFP4 and MXFP8 tensor is a deterministic function of the official tensor and, for edited writers, of a 1.3 MB edit file. Anyone holding the source, the edit and the scripts can regenerate them and compare. That reproducibility is what the old checkpoint lacked.
- **The model is uncensored by design.** It answers requests that the stock model refuses, and it serves only my own clients on my own network. Provenance addresses tampering; it does nothing to make an uncensored model appropriate for untrusted users.

[Cyera's recommendation](https://www.cyera.com/research/phantom-injection-hidden-prompts-inside-model-weights) to use weights from vendors you trust is sound, but it leaves a gap in practice. Most people who run quantized models locally download them from community publishers, because the official release is too large for their hardware or lacks the format their GPU runs best. The quantized file is the artifact that executes, and it is usually the one with the weakest provenance. For a model that drives agents with shell access, I now treat a reproducible build from official weights as the minimum standard.

--------------------------------------------------
# Wrapping Up

The rebuild took about an evening of wall-clock time and less than an hour of downtime on one machine. In exchange, the model behind my agents now has a short, complete provenance: an official revision with verified hashes, a 1.3 MB edit measured from pinned prompts, a quantization performed with ModelOpt's own routines, and a verification report covering every tensor. It is also faster on both GPUs than the checkpoint it replaced.

If you serve a community quantization of an open-weight model, the useful first step costs very little: find the exact revision you pinned and check whether it still exists. Mine did not.
