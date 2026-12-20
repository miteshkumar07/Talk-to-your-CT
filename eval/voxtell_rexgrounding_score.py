"""Scores and pictures for eval/voxtell_rexgrounding.py: VoxTell against the ReXGroundingCT ground truth.

    PYTHONPATH=. python eval/voxtell_rexgrounding_score.py train_2617_b_2     (env ct)
Output: data/processed/rexgrounding/<scan>/{scores.json, compare.png}. Patient's left = right side of the picture.
"""

import json
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import nibabel as nib
import numpy as np
from scipy import ndimage as ndi

from eval.voxtell_experiment import ROOT


def load(p):
    return np.asanyarray(nib.load(p).dataobj)


def score(gt: np.ndarray, m: np.ndarray, ml: float, zooms) -> dict:
    g, both = gt > 0, int(((gt > 0) & m).sum())
    ids = [i for i in np.unique(gt) if i]
    gap = float(ndi.distance_transform_edt(~g, sampling=zooms)[m].min()) if m.any() else None
    return {"dice": round(2 * both / max(int(g.sum()) + int(m.sum()), 1), 3), "gt_ml": round(g.sum() * ml, 2),
            "mark_ml": round(m.sum() * ml, 2), "gt_found": round(both / int(g.sum()), 3),
            "mark_correct": round(both / int(m.sum()), 3) if m.any() else None,
            "spots_touched": f"{sum(bool((m & (gt == i)).any()) for i in ids)}/{len(ids)}",
            "nearest_mm": None if gap is None else round(gap, 1)}


def main(scan: str) -> None:
    out = ROOT / "data/processed/rexgrounding" / scan
    texts = json.loads((ROOT / "data/raw/ReXGroundingCT" / scan / "findings.json").read_text())["findings"]
    img = nib.load(out / "ct_air.nii.gz")
    ct, gt, z = np.asanyarray(img.dataobj), load(out / "gt.nii.gz"), img.header.get_zooms()[:3]
    ml = float(np.prod(z)) / 1000
    app = json.loads((out / "app/findings.json").read_text())
    app_lab = load(out / "app/findings.nii.gz")
    res, fig = {}, plt.subplots(len(texts), 4, figsize=(17, 4.5 * len(texts)), squeeze=False)
    for row, (k, t) in enumerate(texts.items()):
        g = gt[..., int(k)]
        marks = {n: load(out / n / f"f{k}.nii.gz") > 0 for n in ("raw", "air") if (out / n / f"f{k}.nii.gz").exists()}
        res[k] = {"finding": t, **{n: score(g, m, ml, z) for n, m in marks.items()}}
        s = int((g > 0).sum((0, 1)).argmax())
        q = np.argwhere(g[..., s] > 0)
        c, h = (q.min(0) + q.max(0)) // 2, max(int((q.max(0) - q.min(0)).max() * 0.9), 50)
        cut = tuple(slice(max(a - h, 0), a + h) for a in c)
        m = marks["raw"]  # "air" gives the same marks, so it is only in scores.json
        s2, cut2 = s, cut
        if m.any():
            s2 = int(m.sum((0, 1)).argmax())
            q2 = np.argwhere(m[..., s2])
            c2, h2 = (q2.min(0) + q2.max(0)) // 2, max(int((q2.max(0) - q2.min(0)).max() * 0.9), 50)
            cut2 = tuple(slice(max(a - h2, 0), a + h2) for a in c2)
        d = res[k]["raw"]["dice"]
        panels = [(f"CT (slice {s})", s, cut, False, False), ("Ground truth (green)", s, cut, True, False),
                  (f"VoxTell (red), same slice, 3D Dice {d:.2f}", s, cut, False, True),
                  (f"Both, where VoxTell marks most (slice {s2})", s2, cut2, True, True)]
        for ax, (name, sl, ct_cut, with_gt, with_vox) in zip(fig[1][row], panels):
            show = lambda a: a[..., sl][ct_cut][::-1, ::-1].T  # RAS -> patient's right on the picture's left, front on top
            ax.imshow(show(ct), cmap="gray", vmin=-1350, vmax=150)
            for on, mask, colour in ((with_gt, g > 0, "lime"), (with_vox, m, "red")):
                if on and show(mask).any():
                    ax.contour(show(mask).astype(float), levels=[0.5], colors=colour, linewidths=1.6)
            if with_vox and not show(m).any():
                ax.text(0.5, 0.04, "VoxTell: nothing here", color="red", ha="center", transform=ax.transAxes, fontsize=12, weight="bold")
            ax.set_title(name, fontsize=11)
            ax.axis("off")
        fig[1][row][0].text(0, 1.1, f"{int(k) + 1}. {t}", transform=fig[1][row][0].transAxes, fontsize=13, weight="bold")
    res["app"] = [{"name": it["name"], "kind": it["kind"], "text": it["text"], "status": it.get("status"), "prompt": it.get("used_prompt"),
                   **({f"vs_gt{k}": score(gt[..., int(k)], app_lab == it["label"], ml, z) for k in texts} if it.get("label") else {})}
                  for it in app["items"]]
    (out / "scores.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    fig[0].subplots_adjust(left=0.01, right=0.99, top=0.96, bottom=0.01, wspace=0.03, hspace=0.25)
    fig[0].savefig(out / "compare.png", dpi=80)


if __name__ == "__main__":
    main(sys.argv[1])
