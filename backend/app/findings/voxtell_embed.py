"""Turn prompts into VoxTell text vectors with the 4-bit Qwen3-Embedding-4B (MLX), in its own process (env `voxtell`).

Same steps as voxtell/utils/text_embedding.py and predictor.embed_text_prompts: lower-case, instruction wrapper,
last-token pooling, NO normalization. Offline.

    python backend/app/findings/voxtell_embed.py out.npz "lung mass" "nodule in the left adrenal gland" ...
"""

import os
import sys
import time

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

import mlx.core as mx
import numpy as np
from huggingface_hub import snapshot_download
from mlx_lm import load

INSTRUCT = "Given an anatomical term query, retrieve the precise anatomical entity and location it represents"


def embed(prompts: list[str]) -> tuple[dict, dict]:
    t0 = time.perf_counter()
    model, tok = load(snapshot_download("mlx-community/Qwen3-Embedding-4B-4bit-DWQ", local_files_only=True))
    load_s, out = time.perf_counter() - t0, {}
    eot = tok.convert_tokens_to_ids("<|endoftext|>")
    for p in prompts:
        ids = tok.encode(f"Instruct: {INSTRUCT}\nQuery: {p.lower()}")
        if ids[-1] != eot:  # the original tokenizer ends every text with this token; it is the pooled one
            ids.append(eot)
        h = model.model(mx.array([ids]))[0, -1].astype(mx.float32)
        out[p.lower()] = np.array(h)
    return out, {"load_s": round(load_s, 2), "total_s": round(time.perf_counter() - t0, 2),
                 "peak_gb": round(mx.get_peak_memory() / 1e9, 2)}


if __name__ == "__main__":
    vecs, stats = embed(sys.argv[2:])
    np.savez(sys.argv[1], prompts=np.array(list(vecs)), vectors=np.stack(list(vecs.values())))
    print(stats)
