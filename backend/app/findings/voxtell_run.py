"""Run VoxTell on one session's CT in its own process (env `voxtell`), on the Apple GPU (MPS). Offline.

Input: a job file {"ct": path, "out": folder, "half": bool, "tile_step": 0.5,
                   "groups": [{"name": "full", "box": null or [[x0,y0,z0],[x1,y1,z1]],
                               "prompts": {"mask_name": "prompt text"}, "vectors": null or "qwen.npz"}]}
One group = one pass over the CT (or over the box), all its prompts together. vectors null = ready-made bank.
Output: <out>/<mask_name>.nii.gz (uint8, same grid as the CT) and <out>/run.json (seconds, memory, voxels).
"""

import json
import os
import resource
import sys
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import nibabel as nib
import numpy as np
import torch
from voxtell.inference.predictor import VoxTellPredictor


def main(job: dict) -> None:
    out = Path(job["out"])
    out.mkdir(parents=True, exist_ok=True)
    dev = torch.device(job.get("device", "mps"))
    img = nib.load(job["ct"])
    assert nib.aff2axcodes(img.affine) == ("R", "A", "S"), "VoxTell needs RAS"
    ct = np.asanyarray(img.dataobj).astype(np.float32)
    # VoxTell's reader (nnU-Net NibabelIOWithReorient) gives arrays as z, y, x
    zyx = ct.transpose(2, 1, 0)
    if job.get("clip"):  # test option: padding (-8192) and stray values back to the CT range
        zyx = np.clip(zyx, -1024, 3071)
    t0 = time.perf_counter()
    p = VoxTellPredictor(device=dev)
    p.tile_step_size = job.get("tile_step", 0.5)
    half = job.get("half", False)
    if half:
        p.network = p.network.half()
        # PyTorch has no 16-bit ConvTranspose3d on MPS: run only those layers in 32-bit.
        for m in p.network.modules():
            if isinstance(m, torch.nn.ConvTranspose3d):
                m.float()
                m.forward = lambda x, _f=m.forward: _f(x.float()).half()
        fwd = p.network.forward
        p.network.forward = lambda x, t: [o.float() for o in fwd(x.half(), t.half())]
    run = {"load_s": round(time.perf_counter() - t0, 1), "half": half, "groups": []}
    for g in job["groups"]:
        t1 = time.perf_counter()
        names, prompts = list(g["prompts"]), [v.lower() for v in g["prompts"].values()]
        if g.get("vectors"):
            z = np.load(g["vectors"])
            bank = dict(zip(z["prompts"].tolist(), z["vectors"]))
        else:
            bank = p.embedding_bank
        missing = [q for q in prompts if q not in bank]
        assert not missing, f"no vector for {missing}"
        emb = torch.from_numpy(np.stack([np.asarray(bank[q], np.float32) for q in prompts]))[None].to(dev)
        # z-score from the WHOLE scan, also for a box, so grey values mean the same in both
        mean, std = float(zyx.mean()), float(zyx.std())
        (x0, y0, z0), (x1, y1, z1) = g.get("box") or ((0, 0, 0), ct.shape)
        data = torch.from_numpy((zyx[z0:z1, y0:y1, x0:x1] - mean) / max(std, 1e-8))[None].contiguous()
        native, mm = tuple(data.shape[1:]), img.header.get_zooms()[0]
        if mm < 0.7 and job.get("resample", True):  # VoxTell's own predictor never resamples
            small = (native[0], round(native[1] * mm / 0.8), round(native[2] * mm / 0.8))
            data = torch.nn.functional.interpolate(data[None], size=small, mode="trilinear", align_corners=False)[0]
        n_win = len(p._internal_get_sliding_window_slicers(tuple(max(a, b) for a, b in zip(data.shape[1:], p.patch_size))))
        logits = p.predict_sliding_window_return_logits(data, emb)
        prob = torch.sigmoid(logits.float()).amax(dim=(1, 2, 3)).cpu().numpy()
        masks = logits > 0
        if tuple(masks.shape[1:]) != native:
            masks = torch.nn.functional.interpolate(masks[None].float(), size=native, mode="nearest")[0] > 0.5
        masks = masks.cpu().numpy()
        del logits
        res = {}
        for n, q, m, pr in zip(names, prompts, masks, prob):
            full = np.zeros(ct.shape, np.uint8)
            full[x0:x1, y0:y1, z0:z1] = m.transpose(2, 1, 0)
            nib.save(nib.Nifti1Image(full, img.affine), out / f"{n}.nii.gz")
            res[n] = {"prompt": q, "voxels": int(full.sum()), "max_prob": round(float(pr), 3)}
        run["groups"].append({"name": g["name"], "windows": n_win, "wall_s": round(time.perf_counter() - t1, 1), "masks": res})
        print(g["name"], n_win, "windows", run["groups"][-1]["wall_s"], "s", {k: (v["voxels"], v["max_prob"]) for k, v in res.items()}, flush=True)
    run["total_s"] = round(time.perf_counter() - t0, 1)
    run["peak_rss_gb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)
    run["mps_driver_gb"] = round(torch.mps.driver_allocated_memory() / 1e9, 2) if dev.type == "mps" else None
    (out / "run.json").write_text(json.dumps(run, indent=1))
    print({k: v for k, v in run.items() if k != "groups"})


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[1]).read_text()))
