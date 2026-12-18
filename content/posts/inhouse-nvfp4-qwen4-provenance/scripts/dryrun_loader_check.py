"""Check our memmap loader against a plain transformers from_pretrained on the tiny slice (same logits)."""
import sys, torch
from transformers import AutoTokenizer, Qwen4MoeForConditionalGeneration
import q4lib
d = sys.argv[1]
tok = AutoTokenizer.from_pretrained(d, trust_remote_code=True)
ids = torch.tensor([tok.encode("The Rhine flows from the Swiss Alps to the North Sea.")])
ref = Qwen4MoeForConditionalGeneration.from_pretrained(d, dtype=torch.bfloat16, device_map="cpu").eval()
with torch.no_grad(): r = ref.model.language_model(input_ids=ids, use_cache=False).last_hidden_state.float()
del ref
ours, info = q4lib.load_text_model(d, device="cpu")
with torch.no_grad(): o = ours.model.language_model(input_ids=ids, use_cache=False).last_hidden_state.float()
print("loader info", {k: (v if not isinstance(v, list) else len(v)) for k, v in info.items()})
print("max abs diff vs from_pretrained:", (o - r).abs().max().item(), "rel:", ((o - r).norm() / r.norm()).item())
assert torch.allclose(o, r, atol=1e-3, rtol=1e-3), "loader mismatch"
print("LOADER OK")
