"""TotalSegmentator wrapper: ct.nii.gz (RAS, int16) -> seg.nii.gz (uint8 multilabel, same grid).

Always call `segment_ct()` from the pipeline: it runs TotalSegmentator in a child process
so its ~3.5 GB of torch/MPS memory is fully released before MedGemma is loaded.

Notes for TotalSegmentator 2.18.0:
- `totalsegmentator.python_api.totalsegmentator(input, output, ml, fast, device, quiet, ...)`
  returns a multilabel Nifti1Image; `device="gpu"` silently falls back to cpu without CUDA,
  so `device="mps"` is passed.
- Label map: `totalsegmentator.map_to_binary.class_map["total"]` (117 classes, 1-based).
- Telemetry: `python_api` does `from totalsegmentator.config import send_usage_stats` and
  POSTs to stats.totalsegmentator.com when `~/.totalsegmentator/config.json` has
  `send_usage_stats: true` (setup_totalseg() recreates it as true if missing). This module disables the
  flag AND replace `python_api.send_usage_stats` with a no-op, and count any `requests` calls.
- Weights: `download_pretrained_weights()` only downloads when the weights folder is missing.

CLI (used by segment_ct; also runnable by hand):
    python -m backend.app.ct.segment <ct.nii.gz> <seg.nii.gz>
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_TIMEOUT_S = 600  # a scan takes about 25 s; env SEGMENT_TIMEOUT_S changes the limit


def disable_totalseg_telemetry() -> None:
    """Set send_usage_stats=false in TotalSegmentator's config and no-op its stats sender."""
    from totalsegmentator import python_api
    from totalsegmentator.config import get_totalseg_dir, setup_totalseg

    config = setup_totalseg()  # creates config.json if missing (with send_usage_stats=True)
    if config.get("send_usage_stats", True):
        config["send_usage_stats"] = False
        (get_totalseg_dir() / "config.json").write_text(json.dumps(config, indent=4))
    python_api.send_usage_stats = lambda *args, **kwargs: None


def class_map_total() -> dict[int, str]:
    """Label id -> organ key, read from the installed TotalSegmentator package."""
    from totalsegmentator.map_to_binary import class_map

    return dict(class_map["total"])


def _run_in_this_process(ct_path: Path, seg_path: Path, fast: bool, device: str) -> dict:
    """Run TotalSegmentator here. Only meant for the child process started by segment_ct()."""
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    import nibabel as nib
    import numpy as np
    import requests
    from totalsegmentator.python_api import totalsegmentator

    from backend.app.session.store import peak_rss_gb

    # Count every HTTP call made through `requests` (the only HTTP client TotalSegmentator uses).
    net_calls: list[str] = []
    orig_request = requests.Session.request

    def _audit(self, method, url, *args, **kwargs):
        net_calls.append(f"{method} {url}")
        return orig_request(self, method, url, *args, **kwargs)

    requests.Session.request = _audit
    disable_totalseg_telemetry()

    t0 = time.perf_counter()
    ct_img = nib.load(str(ct_path))
    seg_img = totalsegmentator(ct_img, None, ml=True, fast=fast, device=device, quiet=True)
    seg = np.asanyarray(seg_img.dataobj).astype(np.uint8)

    if seg.shape != ct_img.shape:
        raise RuntimeError(f"seg shape {seg.shape} != ct shape {ct_img.shape}")
    if not np.allclose(seg_img.affine, ct_img.affine, atol=1e-3):
        raise RuntimeError("seg affine differs from ct affine; grids would not line up")

    out = nib.Nifti1Image(seg, ct_img.affine)
    out.set_data_dtype(np.uint8)
    seg_path.parent.mkdir(parents=True, exist_ok=True)
    nib.save(out, str(seg_path))

    return {
        "wall_s": round(time.perf_counter() - t0, 3),
        "peak_rss_gb": peak_rss_gb(),
        "fast": fast,
        "device": device,
        "num_labels_present": int(len(np.unique(seg)) - 1),
        "network_calls": net_calls,
    }


def segment_ct(ct_path: str | Path, seg_path: str | Path, fast: bool = True, device: str = "mps") -> dict:
    """Segment in an isolated child process; return its stats (wall_s, peak_rss_gb, ...).

    The child stays in the pipeline's process group, so stopping the group stops it too.
    """
    cmd = [sys.executable, "-m", "backend.app.ct.segment", str(ct_path), str(seg_path), "--device", device]
    if not fast:
        cmd.append("--full")
    env = {**os.environ, "PYTORCH_ENABLE_MPS_FALLBACK": "1"}
    timeout_s = float(os.environ.get("SEGMENT_TIMEOUT_S", DEFAULT_TIMEOUT_S))
    try:  # subprocess.run kills the child when the time is over
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Finding the organs took longer than {timeout_s:.0f} s and was stopped.") from None
    if proc.returncode != 0:
        raise RuntimeError(f"segmentation failed (exit {proc.returncode}):\n{proc.stderr[-3000:]}")
    # Child prints one JSON line last; TotalSegmentator may print other lines before it.
    return json.loads(proc.stdout.strip().splitlines()[-1])


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Run TotalSegmentator (total task) on a RAS CT.")
    ap.add_argument("ct")
    ap.add_argument("seg")
    ap.add_argument("--full", action="store_true", help="1.5 mm model instead of fast 3 mm")
    ap.add_argument("--device", default="mps")
    args = ap.parse_args()
    stats = _run_in_this_process(Path(args.ct), Path(args.seg), fast=not args.full, device=args.device)
    print(json.dumps(stats))


if __name__ == "__main__":
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    main()
