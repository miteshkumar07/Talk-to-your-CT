"""MedGemma 2 E4B (4-bit MLX) engine: load once per process, generate text or validated JSON.

Notes for mlx-vlm 0.7.11 (same calls as scripts/benchmark.py):
- `mlx_vlm.load(path) -> (model, processor)`, `mlx_vlm.utils.load_config(path)`
- NOT `mlx_vlm.utils.get_model_path`: it calls `huggingface_hub.snapshot_download` online. The
  cached snapshot is resolved with `snapshot_download(..., local_files_only=True)` and set HF_HUB_OFFLINE /
  HF_HUB_DISABLE_TELEMETRY before huggingface_hub is imported. Every socket connect is counted.
- `mlx_vlm.prompt_utils.apply_chat_template(processor, config, prompt: str, num_images=n)`
- `mlx_vlm.generate(model, processor, prompt, image=None|list[str], verbose=False, max_tokens=, temperature=)`
  -> GenerationResult(text, prompt_tokens, generation_tokens, prompt_tps, generation_tps, peak_memory)
- Audio input: `apply_chat_template(..., num_audios=1)` puts `<|audio|>` in the prompt and
  `generate(..., audio=[wav_path])` reads the file (mlx_vlm.utils.read_audio); see transcribe().
The whole conversation goes in ONE user message (no system/multi-role messages) to stay on the
simple template path. The template ends with the model-turn marker; generate_json() prefills "{" there,
which forces a JSON reply and stops the model from starting a free-text "thought" section first.
To run MedGemma 1.5 4B instead, put mlx-community/medgemma-1.5-4b-it-4bit in MODEL_ID and
bump SUMMARY_VERSION in summary.py.
"""

from __future__ import annotations

import os
import socket
import sys
import re
import time

# Read by huggingface_hub at import time: no Hub requests, no telemetry.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

from pydantic import BaseModel, ValidationError

from backend.app.llm.schema import extract_json, repair_truncated_json
from backend.app.mlx_thread import on_mlx

MODEL_ID = "nativ-community/medgemma-2-E4B-it-4bit"
MLX_VLM_PATTERNS = ["*.json", "*.jsonl", "*.safetensors", "*.py", "*.model", "*.tiktoken", "*.txt", "*.jinja"]

TRANSCRIBE_PROMPT = "Transcribe this audio exactly, word for word. Reply with only the transcript."

# Junk the model sometimes puts around a transcript: markup tokens ("<turn|>") and a leftover
# fragment at the very start that ends in a bracket ("ate]. Hi, how are you?").
# Its private notes: "<|channel>thought ... <channel|>". The model wrote them on near-silence even with
# thinking off ("thought * Audio content: 'and' ..."); they are never part of what was said.
_THOUGHT = re.compile(r"<\|channel>.*?(<channel\|>|$)", re.S)
_MARKUP = re.compile(r"<\|?[^<>\s]{0,24}\|?>")
_LEADING_JUNK = re.compile(r"^\s*[^\s\[\]]{0,15}[\]>]\s*[.,:;]?\s+")


def clean_transcript(text: str) -> str:
    text = _THOUGHT.sub(" ", text)
    if re.match(r"\s*thought\b", text, re.I) and "*" in text:  # notes whose markers were already dropped
        return ""
    text = _MARKUP.sub(" ", text)
    text = _LEADING_JUNK.sub("", text)
    return " ".join(text.split()).strip().strip('"')


_engine: "Engine | None" = None
NETWORK_CALLS: list[str] = []  # every socket connect made by this process after the engine module loads


def _audit_connect(orig):
    def connect(self, address):
        NETWORK_CALLS.append(str(address))
        return orig(self, address)

    return connect


socket.socket.connect = _audit_connect(socket.socket.connect)


class Engine:
    def __init__(self, model_id: str = MODEL_ID):
        # Never hold TotalSegmentator and MedGemma in one process (16 GB of memory). Segmentation runs in a
        # child process (ct/segment.py), so these modules must never be imported here.
        loaded = [m for m in ("totalsegmentator.python_api", "nnunetv2") if m in sys.modules]
        if loaded:
            raise RuntimeError(f"refusing to load MedGemma: segmentation modules loaded {loaded}")

        import mlx.core as mx
        from huggingface_hub import snapshot_download
        from mlx_vlm import load
        from mlx_vlm.utils import load_config

        self._mx = mx
        # Cache only (raises if missing). Same file patterns mlx-vlm's get_model_path downloads.
        path = snapshot_download(model_id, local_files_only=True, allow_patterns=MLX_VLM_PATTERNS)
        t0 = time.perf_counter()
        self.model, self.processor = load(path)
        self.config = load_config(path)
        self.load_s = round(time.perf_counter() - t0, 2)
        self.model_id = model_id

    def generate(
        self, prompt: str, max_tokens: int = 512, images: list[str] | None = None, prefill: str = ""
    ) -> tuple[str, dict]:
        """prefill is appended after the model-turn marker and prepended to the returned text."""
        return on_mlx(self._generate, prompt, max_tokens, images, prefill)

    def _generate(self, prompt: str, max_tokens: int, images: list[str] | None, prefill: str) -> tuple[str, dict]:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template

        formatted = apply_chat_template(self.processor, self.config, prompt, num_images=len(images or [])) + prefill
        self._mx.reset_peak_memory()
        t0 = time.perf_counter()
        res = generate(
            self.model, self.processor, formatted,
            image=images or None, verbose=False, max_tokens=max_tokens, temperature=0.0,
        )
        stats = {
            "latency_s": round(time.perf_counter() - t0, 2),
            "prompt_tokens": res.prompt_tokens,
            "generation_tokens": res.generation_tokens,
            "generation_tps": round(res.generation_tps, 1),
            "mlx_peak_gb": round(res.peak_memory, 2),
            "num_images": len(images or []),
            "network_calls": len(NETWORK_CALLS),
        }
        return prefill + res.text, stats

    def transcribe(self, wav_path: str, max_tokens: int = 120) -> tuple[str, dict]:
        """MedGemma 2's own hearing: a spoken question (16 kHz mono WAV) -> text, word for word."""
        return on_mlx(self._transcribe, wav_path, max_tokens)

    def _transcribe(self, wav_path: str, max_tokens: int) -> tuple[str, dict]:
        from mlx_vlm import generate
        from mlx_vlm.prompt_utils import apply_chat_template

        formatted = apply_chat_template(self.processor, self.config, TRANSCRIBE_PROMPT, num_images=0, num_audios=1)
        self._mx.reset_peak_memory()
        t0 = time.perf_counter()
        res = generate(self.model, self.processor, formatted, audio=[wav_path], verbose=False,
                       max_tokens=max_tokens, temperature=0.0)
        text = clean_transcript(res.text)
        return text, {"stt_s": round(time.perf_counter() - t0, 2), "prompt_tokens": res.prompt_tokens,
                      "mlx_peak_gb": round(res.peak_memory, 2), "network_calls": len(NETWORK_CALLS)}

    def generate_json(
        self, prompt: str, model_cls: type[BaseModel], max_tokens: int = 320, images: list[str] | None = None
    ) -> tuple[BaseModel | None, dict]:
        """Generate and validate; retry once with the error appended. Returns (None, stats) if both fail."""
        attempts: list[dict] = []
        current = prompt
        for _ in range(2):
            text, stats = self.generate(current, max_tokens=max_tokens, images=images, prefill="{")
            attempts.append(stats)
            try:
                obj = model_cls.model_validate(extract_json(text))
                return obj, _merge(attempts, error=None, repaired=False)
            except (ValueError, ValidationError) as e:
                if stats["generation_tokens"] >= max_tokens:  # cut off mid-JSON: keep what is complete
                    try:
                        obj = model_cls.model_validate(repair_truncated_json(text))
                        return obj, _merge(attempts, error=None, repaired=True)
                    except (ValueError, ValidationError):
                        pass
                err = str(e).splitlines()[0][:300]
                current = (
                    f"{prompt}\n\nYour previous output was not valid JSON for the schema ({err}). "
                    "Reply again with ONLY the JSON object."
                )
        return None, _merge(attempts, error=err, raw=text[:500])


def _merge(attempts: list[dict], **extra) -> dict:
    """Sum latency/tokens over attempts (the user waits for all of them)."""
    out = dict(attempts[-1])
    out["latency_s"] = round(sum(a["latency_s"] for a in attempts), 2)
    out["generation_tokens"] = sum(a["generation_tokens"] for a in attempts)
    out["mlx_peak_gb"] = max(a["mlx_peak_gb"] for a in attempts)
    out["attempts"] = len(attempts)
    out.update(extra)
    return out


def release_engine() -> bool:
    """Free the model's memory (before a new scan is segmented). The next get_engine() loads it again (~3 s)."""
    return on_mlx(_release_engine)


def _release_engine() -> bool:
    global _engine
    if _engine is None:
        return False
    import gc

    mx, _engine = _engine._mx, None
    gc.collect()
    mx.clear_cache()
    return True


def get_engine() -> Engine:
    """The loaded model; loading happens on the MLX thread (see backend/app/mlx_thread.py)."""
    return on_mlx(_get_engine)


def _get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = Engine()
    return _engine
