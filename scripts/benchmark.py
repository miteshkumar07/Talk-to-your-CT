"""Speed and memory benchmark: TotalSegmentator and MedGemma (4-bit MLX) in isolated subprocesses.

Never loads TotalSegmentator and MedGemma in the same process (16 GB unified memory limit).
Written for TotalSegmentator 2.18.0 and mlx-vlm 0.7.11.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_CT = "data/raw/AMOS-MM/imagesVa/amos_0155.nii.gz"
DEFAULT_MODEL = "nativ-community/medgemma-2-E4B-it-4bit"  # the app's model (backend/app/llm/engine.py MODEL_ID)
DEFAULT_OUT = "data/processed/p0_benchmark.json"


def _peak_rss_gb() -> float:
    """Return process peak RSS in GB (macOS ru_maxrss is in bytes; Linux is KiB)."""
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return rss / (1024**3)
    return rss / (1024**2)


def _extract_demo_slices(ct_path: Path, out_dir: Path, num_slices: int) -> list[str]:
    """Save `num_slices` middle axial CT slices with soft-tissue window (WL=40, WW=400) as PNGs."""
    import numpy as np
    import SimpleITK as sitk
    from PIL import Image

    img = sitk.ReadImage(str(ct_path))
    arr = sitk.GetArrayFromImage(img).astype(np.float32)  # (Z, Y, X)
    z_total = arr.shape[0]
    if num_slices == 1:
        indices = [z_total // 2]
    else:
        lo, hi = int(z_total * 0.35), int(z_total * 0.65)
        indices = np.linspace(lo, max(lo, hi - 1), num_slices, dtype=int).tolist()

    paths: list[str] = []
    wl, ww = 40.0, 400.0
    low, high = wl - ww / 2.0, wl + ww / 2.0
    for idx in indices:
        sl = np.clip((arr[idx] - low) / (high - low), 0.0, 1.0)
        u8 = (sl * 255.0).astype(np.uint8)
        p = out_dir / f"slice_{idx:03d}.png"
        Image.fromarray(u8, mode="L").convert("RGB").save(p)
        paths.append(str(p))
    return paths


def run_seg_stage(ct_path: str, mode: str, device: str, out_mask: str | None) -> dict:
    """Run TotalSegmentator once in this process and measure wall time & peak RSS."""
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    import SimpleITK as sitk
    from totalsegmentator.python_api import totalsegmentator

    ct = Path(ct_path)
    if not ct.exists():
        raise FileNotFoundError(f"CT file not found: {ct}")

    img = sitk.ReadImage(str(ct))
    size = list(img.GetSize())
    spacing = [round(s, 3) for s in img.GetSpacing()]

    fast = mode == "fast"
    fastest = mode == "fastest"
    if mode not in ("full", "fast", "fastest"):
        raise ValueError(f"Unsupported mode: {mode}")

    with tempfile.TemporaryDirectory() as tmpdir:
        target = Path(out_mask) if out_mask else Path(tmpdir) / f"seg_{mode}.nii.gz"
        target.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        totalsegmentator(
            input=str(ct),
            output=str(target),
            ml=True,
            fast=fast,
            fastest=fastest,
            device=device,
            quiet=True,
        )
        wall_s = time.perf_counter() - t0
        mask_size_mb = target.stat().st_size / (1024**2) if target.exists() else 0.0

    return {
        "stage": f"seg_{mode}",
        "ct": str(ct),
        "ct_size": size,
        "ct_spacing_mm": spacing,
        "mode": mode,
        "device": device,
        "wall_s": round(wall_s, 2),
        "peak_rss_gb": round(_peak_rss_gb(), 3),
        "mask_size_mb": round(mask_size_mb, 2),
    }


def run_llm_stage(model_id: str, ct_path: str | None, num_slices: int, max_tokens: int) -> dict:
    """Load 4-bit MedGemma via mlx-vlm and benchmark text-only and (optionally) vision prompts."""
    import mlx.core as mx
    from mlx_vlm import generate, load
    from mlx_vlm.prompt_utils import apply_chat_template
    from mlx_vlm.utils import get_model_path, load_config

    # Resolve/download outside load timer so load_s measures pure local load time.
    local_path = get_model_path(model_id)

    t0 = time.perf_counter()
    model, processor = load(local_path)
    config = load_config(local_path)
    load_s = time.perf_counter() - t0

    text_prompt = (
        "Report excerpt: 'A 6.5 mm low-density cystic lesion is observed in the right kidney.'\n"
        "Patient question: 'What does this mean?'\n"
        "Respond in 2 plain-language sentences. Do not diagnose; suggest discussing with their doctor."
    )
    formatted_text = apply_chat_template(processor, config, text_prompt, num_images=0)

    mx.reset_peak_memory()
    t_gen0 = time.perf_counter()
    res_text = generate(
        model,
        processor,
        formatted_text,
        image=None,
        max_tokens=max_tokens,
        temperature=0.0,
    )
    text_wall_s = time.perf_counter() - t_gen0

    result: dict = {
        "stage": "llm",
        "model": model_id,
        "load_s": round(load_s, 2),
        "text_only": {
            "wall_s": round(text_wall_s, 2),
            "prompt_tokens": res_text.prompt_tokens,
            "generation_tokens": res_text.generation_tokens,
            "prompt_tps": round(res_text.prompt_tps, 2),
            "generation_tps": round(res_text.generation_tps, 2),
            "mlx_peak_memory_gb": round(res_text.peak_memory, 3),
            "sample_output": res_text.text.strip()[:300],
        },
        "peak_rss_gb": round(_peak_rss_gb(), 3),
    }

    if ct_path and num_slices > 0:
        with tempfile.TemporaryDirectory() as tmpdir:
            slice_paths = _extract_demo_slices(Path(ct_path), Path(tmpdir), num_slices)
            vision_prompt = (
                "Report excerpt: 'Both kidneys are normal in size and shape.'\n"
                "Briefly describe what anatomical region these CT slices show in 2 sentences."
            )
            formatted_vis = apply_chat_template(
                processor, config, vision_prompt, num_images=len(slice_paths)
            )
            mx.reset_peak_memory()
            t_vis0 = time.perf_counter()
            res_vis = generate(
                model,
                processor,
                formatted_vis,
                image=slice_paths,
                max_tokens=max_tokens,
                temperature=0.0,
            )
            vis_wall_s = time.perf_counter() - t_vis0
            result["vision"] = {
                "num_slices": len(slice_paths),
                "wall_s": round(vis_wall_s, 2),
                "prompt_tokens": res_vis.prompt_tokens,
                "generation_tokens": res_vis.generation_tokens,
                "prompt_tps": round(res_vis.prompt_tps, 2),
                "generation_tps": round(res_vis.generation_tps, 2),
                "mlx_peak_memory_gb": round(res_vis.peak_memory, 3),
                "sample_output": res_vis.text.strip()[:300],
            }
            result["peak_rss_gb"] = round(_peak_rss_gb(), 3)

    return result


def _spawn_stage(args_list: list[str]) -> dict:
    """Run a single benchmark stage in a fresh Python subprocess for strict RAM isolation."""
    cmd = [sys.executable, str(Path(__file__).resolve()), *args_list, "--json-only"]
    proc = subprocess.run(cmd, check=True, text=True, capture_output=True)
    # Last JSON line on stdout (libraries like torch/nnunet may print warnings earlier)
    for line in reversed(proc.stdout.strip().splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            return json.loads(line)
    raise RuntimeError(f"No JSON output from subprocess {cmd}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Isolated speed and memory benchmark for Talk to Your CT.")
    parser.add_argument("--stage", choices=["all", "seg", "llm"], default="all")
    parser.add_argument("--ct", default=DEFAULT_CT, help="Path to input NIfTI CT scan.")
    parser.add_argument("--seg-modes", nargs="+", default=["fast", "full"], choices=["fastest", "fast", "full"])
    parser.add_argument("--mode", default="fast", choices=["fastest", "fast", "full"], help="Used when --stage seg.")
    parser.add_argument("--device", default="mps", help="TotalSegmentator device (mps or cpu).")
    parser.add_argument("--out-mask", default=None, help="Optional path to keep segmentation mask.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Hugging Face repo or local path for MLX MedGemma.")
    parser.add_argument("--num-slices", type=int, default=4, help="Number of axial slices for vision benchmark (0 to skip).")
    parser.add_argument("--max-tokens", type=int, default=128)
    parser.add_argument("--out", default=DEFAULT_OUT, help="Path to write JSON benchmark report.")
    parser.add_argument("--json-only", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.stage == "seg":
        res = run_seg_stage(args.ct, args.mode, args.device, args.out_mask)
        print(json.dumps(res))
        return

    if args.stage == "llm":
        res = run_llm_stage(args.model, args.ct, args.num_slices, args.max_tokens)
        print(json.dumps(res))
        return

    report: dict = {
        "machine": platform.machine(),
        "python": platform.python_version(),
        "ct": args.ct,
        "results": [],
    }

    for mode in args.seg_modes:
        print(f"[P0] Running TotalSegmentator mode={mode} device={args.device} (isolated subprocess)...", flush=True)
        seg_res = _spawn_stage(["--stage", "seg", "--ct", args.ct, "--mode", mode, "--device", args.device])
        report["results"].append(seg_res)
        print(f"     -> wall={seg_res['wall_s']}s, peak_rss={seg_res['peak_rss_gb']} GB", flush=True)

    print(f"[P0] Running MedGemma ({args.model}, num_slices={args.num_slices}) (isolated subprocess)...", flush=True)
    llm_res = _spawn_stage([
        "--stage", "llm",
        "--model", args.model,
        "--ct", args.ct,
        "--num-slices", str(args.num_slices),
        "--max-tokens", str(args.max_tokens),
    ])
    report["results"].append(llm_res)
    print(
        f"     -> load={llm_res['load_s']}s, "
        f"text={llm_res['text_only']['wall_s']}s ({llm_res['text_only']['generation_tps']} tok/s, "
        f"mlx_peak={llm_res['text_only']['mlx_peak_memory_gb']} GB)",
        flush=True,
    )
    if "vision" in llm_res:
        v = llm_res["vision"]
        print(
            f"     -> vision({v['num_slices']} slices)={v['wall_s']}s "
            f"({v['generation_tps']} tok/s, prompt_tps={v['prompt_tps']}, mlx_peak={v['mlx_peak_memory_gb']} GB)",
            flush=True,
        )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\nSaved benchmark report to {out_path}")


if __name__ == "__main__":
    main()
