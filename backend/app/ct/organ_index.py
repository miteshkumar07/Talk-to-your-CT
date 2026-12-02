"""Per-organ geometry from seg.nii.gz -> organs.json.

Conventions (the viewer's zoom relies on these):
- Voxel indices are (i, j, k) on the RAS-canonical ct/seg grid.
- `bbox_vox` = [[i0, j0, k0], [i1, j1, k1]] with INCLUSIVE max.
- `centroid_mm` = seg.affine @ [i, j, k, 1] (RAS world mm, same as NiiVue `vox2mm(vox, matRAS)`).
- Labels with fewer than MIN_VOXELS voxels or MIN_VOLUME_ML are dropped as spurious blobs,
  so an organ that is not really in the scan falls through to "not found".

    python -m backend.app.ct.organ_index data/sessions/amos_0155
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import nibabel as nib
import numpy as np
from scipy import ndimage

MIN_VOXELS = 50
MIN_VOLUME_ML = 0.5


def display_name(organ_key: str) -> str:
    """'kidney_right' -> 'Right kidney', 'lung_upper_lobe_left' -> 'Left lung upper lobe'."""
    words = organ_key.split("_")
    side = next((w for w in ("left", "right") if w in words), None)
    if side:
        words.remove(side)
        words.insert(0, side)
    return " ".join(words).capitalize()


def build_organ_index(seg_img: nib.Nifti1Image, label_map: dict[int, str]) -> dict:
    seg = np.asanyarray(seg_img.dataobj).astype(np.uint8)
    affine = seg_img.affine
    voxel_ml = float(abs(np.linalg.det(affine[:3, :3]))) / 1000.0

    counts = np.bincount(seg.ravel(), minlength=256)
    boxes = ndimage.find_objects(seg)  # boxes[label-1] = slices or None
    present = [lid for lid in range(1, len(boxes) + 1) if boxes[lid - 1] is not None]
    centroids = ndimage.center_of_mass(np.ones_like(seg, dtype=np.uint8), seg, present)

    organs: dict[str, dict] = {}
    for lid, c in zip(present, centroids):
        n = int(counts[lid])
        volume_ml = n * voxel_ml
        key = label_map.get(lid)
        if key is None or n < MIN_VOXELS or volume_ml < MIN_VOLUME_ML:
            continue
        sl = boxes[lid - 1]
        c_vox = [float(v) for v in c]
        c_mm = (affine @ np.array([*c_vox, 1.0]))[:3]
        organs[key] = {
            "label_id": lid,
            "display_name": display_name(key),
            "voxel_count": n,
            "volume_ml": round(volume_ml, 2),
            "bbox_vox": [[s.start for s in sl], [s.stop - 1 for s in sl]],
            "centroid_vox": [round(v, 2) for v in c_vox],
            "centroid_mm": [round(float(v), 2) for v in c_mm],
        }
    return organs


def write_organs_json(seg_path: str | Path, out_path: str | Path) -> dict:
    from backend.app.ct.segment import class_map_total

    organs = build_organ_index(nib.load(str(seg_path)), class_map_total())
    Path(out_path).write_text(json.dumps(organs, indent=2))
    return organs


if __name__ == "__main__":
    sdir = Path(sys.argv[1])
    result = write_organs_json(sdir / "seg.nii.gz", sdir / "organs.json")
    for k, v in sorted(result.items(), key=lambda kv: -kv[1]["volume_ml"]):
        print(f"{v['label_id']:>3} {k:<32} {v['volume_ml']:>9.1f} ml  bbox={v['bbox_vox']}")
    print(f"{len(result)} organs")
