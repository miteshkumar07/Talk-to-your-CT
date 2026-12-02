"""Lightweight CT validation, RAS canonicalization, and int16 standardization.

TotalSegmentator 2.18 and NiiVue 0.69 both handle resampling and HU windowing internally,
so this stage deliberately avoids resampling or intensity normalization. Instead it:
1. Validates 3D shape, positive spacing, finite values, and plausible HU range.
2. Canonicalizes orientation once to RAS (nibabel.as_closest_canonical) so all
   downstream code (organ_index, ROI slice extraction, click-to-organ) shares one grid.
3. Saves ct.nii.gz as int16 (never float64) to halve disk/browser RAM with no HU loss.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import nibabel as nib
import numpy as np
from PIL import Image, ImageDraw


@dataclass
class PreprocessReport:
    input_path: str
    output_path: str
    orig_orientation: list[str]
    orientation: list[str]
    shape: list[int]
    spacing_mm: list[float]
    orig_dtype: str
    dtype: str
    hu_min: int
    hu_max: int
    hu_p01: float
    hu_p99: float
    warnings: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


CT_UNREADABLE = "The CT file could not be read. Please choose a NIfTI file (.nii or .nii.gz) with one 3D scan."


def is_gzip(path: str | Path) -> bool:
    """True when the content is gzip, whatever the file name says."""
    with Path(path).open("rb") as f:
        return f.read(2) == b"\x1f\x8b"


def check_ct_file(path: str | Path) -> None:
    """Read an uploaded CT completely; raise ValueError with a plain message when the pipeline could not use it."""
    try:
        img = nib.load(str(path))
        shape, affine, kind = img.shape, img.affine, img.get_data_dtype().kind
        spacing = nib.affines.voxel_sizes(affine)
    except Exception:
        raise ValueError(CT_UNREADABLE) from None
    if len(shape) != 3:
        raise ValueError(f"This file does not hold one 3D scan (it has {len(shape)} dimensions). "
                         "Please choose a NIfTI file with one 3D scan.")
    small, middle, large = sorted(shape)
    if small < 5 or middle < 32 or large > 2048 or small * middle * large > 1_000_000_000:
        raise ValueError(f"The size of this scan ({' x '.join(map(str, shape))}) does not look like a 3D CT. "
                         "Please choose another file.")
    if kind not in "iuf" or not np.all(np.isfinite(affine)) or not np.all(spacing > 0) or abs(np.linalg.det(affine)) < 1e-9:
        raise ValueError(CT_UNREADABLE)
    try:
        data = img.dataobj.get_unscaled()  # the stored numbers: no float64 copy of the whole scan
        low, high = np.nanmin(data), np.nanmax(data)
    except Exception:  # cut off or damaged
        raise ValueError("The CT file is damaged or not complete. Please export or download it again.") from None
    if not low < high:  # also when every value is NaN
        raise ValueError("The CT file holds no picture: every point has the same value. Please choose another file.")


def preprocess_ct(in_path: str | Path, out_path: str | Path) -> PreprocessReport:
    """Validate, canonicalize to RAS, cast to int16, and save a NIfTI CT volume."""
    src = Path(in_path)
    dst = Path(out_path)
    if not src.exists():
        raise FileNotFoundError(f"CT file not found: {src}")

    img = nib.load(str(src))
    if img.ndim != 3:
        raise ValueError(f"Expected 3D CT volume, got shape {img.shape}")

    orig_orient = list(nib.aff2axcodes(img.affine))
    orig_dtype = str(img.get_data_dtype())

    canon = nib.as_closest_canonical(img)
    orient = list(nib.aff2axcodes(canon.affine))
    if tuple(orient) != ("R", "A", "S"):
        raise ValueError(f"Failed to canonicalize CT to RAS, got {orient}")

    # from the affine, like everything else here (an unusual header can have other numbers in pixdim)
    spacing = [round(float(z), 4) for z in nib.affines.voxel_sizes(canon.affine)]
    if any(s <= 0 or not np.isfinite(s) for s in spacing):
        raise ValueError(f"Invalid voxel spacing: {spacing}")

    # Load in float32 (never float64) so NIfTI scl_slope / scl_inter are applied safely.
    data = canon.get_fdata(dtype=np.float32)
    warnings: list[str] = []

    non_finite = ~np.isfinite(data)
    if np.any(non_finite):
        warnings.append(f"Replaced {int(non_finite.sum())} non-finite voxels with -1024 HU")
        data[non_finite] = -1024.0

    # Percentiles on a stride-4 subsample keep memory & runtime tiny.
    sub = data[::4, ::4, ::2]
    p01, p99 = float(np.percentile(sub, 1)), float(np.percentile(sub, 99))
    raw_min, raw_max = float(data.min()), float(data.max())

    if raw_min < -2100.0:
        warnings.append(f"Very low min intensity ({raw_min:.1f}); check outside-FOV padding")
    if p01 > -400.0:
        warnings.append(
            f"1st percentile HU is {p01:.1f} (expected near -1000 for air); possible HU offset"
        )
    if p99 < 100.0:
        warnings.append(
            f"99th percentile HU is {p99:.1f} (expected >100 for bone/soft tissue); check scaling"
        )
    if raw_max > 10000.0:
        warnings.append(f"High max intensity ({raw_max:.1f}); possible metal artifact or scaling issue")

    data_i16 = np.rint(np.clip(data, -32768.0, 32767.0)).astype(np.int16)
    hu_min, hu_max = int(data_i16.min()), int(data_i16.max())

    hdr = canon.header.copy()
    hdr.set_data_dtype(np.int16)
    hdr.set_slope_inter(1.0, 0.0)

    dst.parent.mkdir(parents=True, exist_ok=True)
    out = nib.Nifti1Image(data_i16, canon.affine, hdr)
    # A NIfTI header holds the position twice, and the two can differ. nibabel reads the sform first, NiiVue the one
    # with the higher code. Write both from the same affine with the same code, so the viewer and the masks agree.
    code = int(hdr["sform_code"]) or int(hdr["qform_code"]) or 1
    out.set_sform(canon.affine, code)
    out.set_qform(canon.affine, code)
    if not np.allclose(out.header.get_qform(), canon.affine, atol=0.01):  # a qform cannot hold a sheared (tilted) grid
        out.header["qform_code"] = 0  # "unknown": every reader then uses the sform
        warnings.append("The scan grid is sheared; its position is saved in the sform only")
    nib.save(out, str(dst))

    return PreprocessReport(
        input_path=str(src),
        output_path=str(dst),
        orig_orientation=orig_orient,
        orientation=orient,
        shape=[int(d) for d in data_i16.shape],
        spacing_mm=spacing,
        orig_dtype=orig_dtype,
        dtype="int16",
        hu_min=hu_min,
        hu_max=hu_max,
        hu_p01=round(p01, 1),
        hu_p99=round(p99, 1),
        warnings=warnings,
    )


def _window_u8(sl: np.ndarray, wl: float = 40.0, ww: float = 400.0) -> np.ndarray:
    lo, hi = wl - ww / 2.0, wl + ww / 2.0
    norm = np.clip((sl.astype(np.float32) - lo) / (hi - lo), 0.0, 1.0)
    return (norm * 255.0).astype(np.uint8)


def save_orientation_preview(ct_path: str | Path, out_png: str | Path) -> Path:
    """Save a 3-panel (Axial / Coronal / Sagittal) radiological orientation sanity PNG.

    Assumes RAS-canonical NIfTI:
      Axial:    top=A, bottom=P, left=R (patient right), right=L
      Coronal:  top=S, bottom=I, left=R (patient right), right=L
      Sagittal: top=S, bottom=I, left=A, right=P
    """
    img = nib.load(str(ct_path))
    ax = nib.aff2axcodes(img.affine)
    if ax != ("R", "A", "S"):
        raise ValueError(f"save_orientation_preview expects RAS volume, got {ax}")

    vol = np.asanyarray(img.dataobj)  # stays int16
    dx, dy, dz = [float(z) for z in img.header.get_zooms()[:3]]
    nx, ny, nz = vol.shape

    panels = [
        ("Axial (R|L, A top)", np.flipud(np.fliplr(vol[:, :, nz // 2].T)), dy / dx, ("R", "L", "A", "P")),
        ("Coronal (R|L, S top)", np.flipud(np.fliplr(vol[:, ny // 2, :].T)), dz / dx, ("R", "L", "S", "I")),
        ("Sagittal (A|P, S top)", np.flipud(np.fliplr(vol[nx // 2, :, :].T)), dz / dy, ("A", "P", "S", "I")),
    ]

    target_h = 360
    rendered: list[Image.Image] = []
    for title, sl, aspect_hw, (lbl_l, lbl_r, lbl_t, lbl_b) in panels:
        u8 = _window_u8(sl)
        pil = Image.fromarray(u8, mode="L").convert("RGB")
        # Scale physical height/width cleanly into a uniform panel height
        phys_h = max(1, int(round(pil.height * aspect_hw)))
        scale = target_h / max(phys_h, pil.width)
        new_w = max(64, int(round(pil.width * scale)))
        new_h = max(64, int(round(phys_h * scale)))
        pil = pil.resize((new_w, new_h), Image.Resampling.BILINEAR)

        canvas = Image.new("RGB", (target_h, target_h + 28), (12, 22, 34))
        ox = (target_h - new_w) // 2
        oy = 26 + (target_h - new_h) // 2
        canvas.paste(pil, (ox, oy))
        draw = ImageDraw.Draw(canvas)
        draw.text((8, 6), title, fill=(125, 211, 252))
        draw.text((6, 26 + target_h // 2 - 6), lbl_l, fill=(250, 204, 21))
        draw.text((target_h - 16, 26 + target_h // 2 - 6), lbl_r, fill=(250, 204, 21))
        draw.text((target_h // 2 - 4, 28), lbl_t, fill=(250, 204, 21))
        draw.text((target_h // 2 - 4, target_h + 10), lbl_b, fill=(250, 204, 21))
        rendered.append(canvas)

    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    combined = Image.new("RGB", (target_h * 3 + 16, target_h + 28), (6, 14, 24))
    for i, p in enumerate(rendered):
        combined.paste(p, (i * (target_h + 8), 0))
    combined.save(out)
    return out
