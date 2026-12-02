"""Phase 2 tests: organ vocabulary, organ index on a synthetic volume, and real session outputs.

Fast: never runs TotalSegmentator (sessions are built by scripts/run_pipeline.py or test_p1).
    python -m tests.test_p2_segmentation
"""

from __future__ import annotations

import json
from pathlib import Path

import nibabel as nib
import numpy as np

from backend.app.ct.organ_index import build_organ_index, display_name
from backend.app.ct.segment import class_map_total
from backend.app.report.organ_vocab import VOCAB, find_organ_mentions, lookup

ROOT = Path(__file__).resolve().parents[1]
SESSIONS = ["amos_0155", "amos_0001", "amos_0004"]


def test_vocab_keys_exist_in_totalsegmentator() -> None:
    valid = set(class_map_total().values())
    bad = {t: k for t, keys in VOCAB.items() if keys for k in keys if k not in valid}
    assert not bad, f"vocab keys not in class_map['total']: {bad}"
    print(f"[vocab] {len(VOCAB)} terms, {sum(v is None for v in VOCAB.values())} unsegmentable, all keys valid")


def test_vocab_matching() -> None:
    def keys(text: str) -> list:
        return [h["organ_keys"] for h in find_organ_mentions(text)]

    assert keys("The gallbladder is normal.") == [["gallbladder"]]
    assert keys("The bladder wall is smooth.") == [["urinary_bladder"]]
    assert keys("a lump in the right lung upper lobe") == [["lung_upper_lobe_right"]]
    assert keys("foci in the low lobe of left lung") == [["lung_lower_lobe_left"]]
    assert keys("right lung volume is reduced") == [["lung_upper_lobe_right", "lung_middle_lobe_right", "lung_lower_lobe_right"]]
    assert keys("intrahepatic bile duct not dilated") == [None]
    assert keys("No enlargement of bilateral hilus.") == [None]
    assert keys("Enlarged lymph nodes in the mediastinum") == [None, None]
    assert keys("nodule in the left adrenal gland") == [["adrenal_gland_left"]]
    assert lookup("Right  Kidney") == ["kidney_right"]

    rep = (ROOT / "data/sessions/amos_0155/report.txt").read_text()
    hits = [(h["term"], h["organ_keys"]) for h in find_organ_mentions(rep)]
    print(f"[vocab] amos_0155 report: {len(hits)} mentions")
    for term, k in hits:
        print(f"    {term!r:28} -> {k or 'NOT SEGMENTABLE'}")


def test_organ_index_synthetic() -> None:
    seg = np.zeros((20, 30, 10), dtype=np.uint8)
    seg[2:6, 10:20, 3:5] = 2  # 4*10*2 = 80 voxels, bbox inclusive [2,10,3]-[5,19,4]
    seg[0, 0, 0] = 5  # 1-voxel blob -> dropped by MIN_VOXELS
    affine = np.diag([2.0, 1.0, 5.0, 1.0])
    affine[:3, 3] = [-10.0, 0.0, 100.0]
    organs = build_organ_index(nib.Nifti1Image(seg, affine), {2: "kidney_right", 5: "liver"})

    assert list(organs) == ["kidney_right"], organs
    k = organs["kidney_right"]
    assert k["voxel_count"] == 80 and k["volume_ml"] == 0.8  # 10 mm^3 per voxel
    assert k["bbox_vox"] == [[2, 10, 3], [5, 19, 4]]
    assert k["centroid_vox"] == [3.5, 14.5, 3.5]
    assert k["centroid_mm"] == [-3.0, 14.5, 117.5]
    assert display_name("lung_upper_lobe_left") == "Left lung upper lobe"
    print("[organ_index] synthetic volume OK")


def test_real_sessions() -> None:
    for sid in SESSIONS:
        d = ROOT / "data" / "sessions" / sid
        if not (d / "organs.json").exists():
            print(f"[{sid}] no organs.json yet (run scripts/run_pipeline.py) - skipped")
            continue
        ct, seg = nib.load(str(d / "ct.nii.gz")), nib.load(str(d / "seg.nii.gz"))
        assert seg.shape == ct.shape and np.allclose(seg.affine, ct.affine)
        assert seg.get_data_dtype() == np.uint8
        organs = json.loads((d / "organs.json").read_text())
        for key, o in organs.items():
            (lo, hi), c = o["bbox_vox"], o["centroid_vox"]
            assert all(lo[i] <= hi[i] < seg.shape[i] for i in range(3)), key
            assert all(lo[i] - 0.5 <= c[i] <= hi[i] + 0.5 for i in range(3)), key
        stages = json.loads((d / "timings.json").read_text())["stages"]
        seg_t = stages.get("segment", {})
        assert seg_t.get("meta", {}).get("network_calls") == [], f"{sid}: network calls during segmentation"
        print(
            f"[{sid}] {len(organs)} organs | segment={seg_t.get('wall_s')}s "
            f"peak={seg_t.get('peak_rss_gb')}GB | organ_index={stages['organ_index']['wall_s']}s | "
            f"liver={organs.get('liver', {}).get('volume_ml')} ml"
        )


def run() -> None:
    test_vocab_keys_exist_in_totalsegmentator()
    test_vocab_matching()
    test_organ_index_synthetic()
    test_real_sessions()
    print("Phase 2 tests PASSED.")


if __name__ == "__main__":
    run()
