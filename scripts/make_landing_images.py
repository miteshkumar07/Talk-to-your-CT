"""Images for the landing page, from the demo scan amos_0155 (public AMOS data).

One axial slice at kidney level, shown as a radiologist sees it (patient's right on the left):
  ct.webp            the CT slice (soft-tissue window)
  organs.webp        all TotalSegmentator organs in the viewer's colours (transparent background)
  <organ>.webp       one organ, white, used as a glow mask for the chat demo
Written to web/src/assets/landing/.

    /opt/miniconda3/envs/ct/bin/python scripts/make_landing_images.py
"""
import json
import time
from pathlib import Path

import nibabel as nib
import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / "data/sessions/amos_0155"
OUT = ROOT / "web/src/assets/landing"
FOCUS = ["kidney_right", "liver", "spleen", "aorta"]  # the organs the chat demo lights up
# same palette as web/src/lib/focus.ts ORGAN_PALETTE
PALETTE = [(226, 122, 112), (111, 176, 214), (176, 142, 214), (124, 196, 150), (226, 178, 104), (214, 128, 170),
           (96, 190, 182), (222, 150, 96), (140, 150, 222), (172, 204, 110), (90, 186, 206), (222, 110, 136),
           (214, 196, 96), (112, 160, 226), (96, 196, 160), (200, 120, 214)]


def to_image(a: np.ndarray) -> np.ndarray:
    """RAS array slice [i, j] -> image rows/cols: anterior up, patient's right on the left."""
    return np.flipud(a.T)[:, ::-1]


def main() -> None:
    t0 = time.perf_counter()
    organs = json.loads((SESSION / "organs.json").read_text())
    ct = nib.load(SESSION / "ct.nii.gz")
    seg = nib.load(SESSION / "seg.nii.gz")
    assert nib.aff2axcodes(ct.affine) == ("R", "A", "S"), nib.aff2axcodes(ct.affine)
    seg_data = np.asarray(seg.dataobj)
    ids = {k: organs[k]["label_id"] for k in FOCUS}
    # the slice where all demo organs are largest together
    z = max(range(seg_data.shape[2]), key=lambda z: min((seg_data[:, :, z] == i).sum() for i in ids.values()))
    hu = np.asarray(ct.dataobj[:, :, z]).astype(np.float32)
    lab = seg_data[:, :, z].astype(np.int32)

    lo, hi = 40 - 200, 40 + 200  # soft-tissue window
    gray = to_image(np.clip((hu - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)
    lab = to_image(lab)
    # keep only the body: the largest bright region, holes filled (removes the scanner table)
    from scipy import ndimage
    parts, n = ndimage.label(gray > 30)
    body = parts == (np.argmax(np.bincount(parts.ravel())[1:]) + 1)
    body = ndimage.binary_dilation(ndimage.binary_fill_holes(body), iterations=2)
    gray = np.where(body, gray, 0).astype(np.uint8)
    lab = np.where(body, lab, 0)
    rows, cols = np.where(lab > 0)  # organs + body wall, not the scanner table under the patient
    pad = 22
    r0, r1, c0, c1 = max(rows.min() - pad, 0), rows.max() + pad, max(cols.min() - pad, 0), cols.max() + pad
    side = max(r1 - r0, c1 - c0)  # square crop around the body
    rc, cc = (r0 + r1) // 2, (c0 + c1) // 2
    r0, c0 = max(rc - side // 2, 0), max(cc - side // 2, 0)
    crop = (slice(r0, r0 + side), slice(c0, c0 + side))
    gray, lab = gray[crop], lab[crop]

    OUT.mkdir(parents=True, exist_ok=True)
    size = (640, 640)
    Image.fromarray(gray).resize(size, Image.LANCZOS).save(OUT / "ct.webp", quality=88)

    rgba = np.zeros((*lab.shape, 4), np.uint8)
    for lid in np.unique(lab[lab > 0]):
        rgba[lab == lid] = (*PALETTE[(lid - 1) % len(PALETTE)], 255)
    Image.fromarray(rgba).resize(size, Image.BILINEAR).filter(ImageFilter.GaussianBlur(0.8)).save(OUT / "organs.webp", lossless=True)

    made = []
    for key, lid in ids.items():
        m = (lab == lid).astype(np.uint8) * 255
        im = Image.fromarray(np.dstack([np.full_like(m, 255)] * 3 + [m])).resize(size, Image.BILINEAR)
        im.filter(ImageFilter.GaussianBlur(1.0)).save(OUT / f"{key}.webp", lossless=True)
        made.append(f"{key} {int((lab == lid).sum())} px")
    files = sorted(OUT.glob("*.webp"))
    print(f"slice z={z} of {seg_data.shape[2]}, crop {side}px -> {size[0]}px; organs on slice: {len(np.unique(lab)) - 1}")
    print("masks:", ", ".join(made))
    print("wrote", ", ".join(f"{f.name} ({f.stat().st_size // 1024} KB)" for f in files), f"in {time.perf_counter() - t0:.1f} s")


if __name__ == "__main__":
    main()
