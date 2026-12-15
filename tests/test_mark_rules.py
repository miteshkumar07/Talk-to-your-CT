"""Checks on VoxTell marks, with small made-up scans. No model.

    PYTHONPATH=. python -m tests.test_mark_rules
"""

import numpy as np

from backend.app.findings import marks


class Fake(marks.Scan):
    """Block of soft tissue: label 1 fills the left half (x < 30), label 2 the right half."""

    def __init__(self, zooms=(1.0, 1.0, 1.0), hu=50, names=("liver", "gallbladder")):
        self.ct, self.seg = np.full((60, 60, 60), hu, np.int16), np.ones((60, 60, 60), np.uint8)
        self.seg[30:] = 2
        self.organs = {names[0]: {"label_id": 1, "display_name": names[0]}, names[1]: {"label_id": 2, "display_name": names[1]}}
        self.zooms, self.ml = zooms, float(np.prod(zooms)) / 1000


def box(*lo_hi) -> np.ndarray:
    m = np.zeros((60, 60, 60), bool)
    m[tuple(slice(a, b) for a, b in lo_hi)] = True
    return m


def item(name, text, organs=("liver",), size=None) -> dict:
    return {"name": name, "organs": list(organs), "size_mm": size, "text": text, "kind": "focal"}


def main() -> None:
    # the part in the neighbouring organ goes, the part in the right organ stays
    sc = Fake()
    good, bad = box((10, 16), (10, 16), (10, 16)), box((32, 39), (10, 20), (10, 20))
    sc.ct[good | bad] = 10
    m, why = marks.clean(good | bad, item("cyst", "multiple cysts"), sc)
    assert why == "shown" and (m == good).all(), why
    assert marks.clean(bad, item("cyst", "a cyst"), sc)[1] == "it marked a neighbouring organ"
    organs = {"liver": {"display_name": "Liver"}, "kidney_right": {"display_name": "Right kidney"}}
    assert marks.with_place("multiple cystic lesions are seen in the parenchyma", ["liver"], organs) == "multiple cystic lesions in the liver"
    assert marks.with_place("a cyst is seen in the right kidney", ["kidney_right"], organs) == "a cyst is seen in the right kidney"

    metal = item("lesion", "a metallic high-density shadow is seen")
    sc.ct[good] = 57
    assert not marks.clean(good, metal, sc)[0].any()
    sc.ct[good] = 900
    assert marks.clean(good, metal, sc)[1] == "shown"

    # the smaller mark is drawn on top, and volume and centre describe what is visible
    big, small = box((5, 25), (5, 25), (5, 25)), box((10, 14), (10, 14), (10, 14))
    plan = [item("fluid", "effusion"), item("lesion", "nodule"), item("lesion", "the same nodule")]
    lab = marks.combine({0: big, 1: small}, plan, sc)
    assert (lab == 2).sum() == small.sum() and plan[0]["ml"] == round((big.sum() - small.sum()) / 1000, 2) and plan[1]["ml"] == 0.06
    for i in (0, 1):
        assert lab[tuple(plan[i]["centre_vox"])] == i + 1, "the jump point must lie on the visible mark"
    lab = marks.combine({1: small, 2: small}, plan, sc)
    assert [plan[1]["label"], plan[2]["label"]].count(None) == 1 and (lab > 0).sum() == small.sum()

    # a cyst in the lung holds air
    lung = Fake(hu=-850, names=("lung_upper_lobe_left", "lung_lower_lobe_left"))
    lung.ct[good] = -960
    assert marks.clean(good, item("cyst", "an air cyst", ["lung_upper_lobe_left"]), lung)[1] == "shown"

    # fluid on both sides stays; the heart inside a ring of fluid is not filled
    two = box((2, 10), (2, 20), (2, 20)) | box((18, 24), (2, 20), (2, 20))
    sc.ct[two] = 10
    assert marks.clean(two, item("fluid", "effusion on the right, effusion on the left"), sc)[0].sum() == two.sum()
    assert marks.clean(two, item("cyst", "cysts are seen in the liver"), sc)[0].sum() == two.sum()  # plural: all parts
    assert marks.clean(two, item("cyst", "a cyst is seen"), sc)[0].sum() < two.sum()
    ring = box((5, 45), (5, 45), (5, 45)) & ~box((8, 42), (8, 42), (0, 60))
    assert marks.smooth(ring, max_hole=30).sum() <= ring.sum() and marks.smooth(ring).sum() > 2 * ring.sum()
    dot = box((5, 20), (5, 20), (5, 20))
    dot[10:12, 10:12] = False
    assert marks.smooth(dot, max_hole=30)[10, 10, 10]

    # 5 mm slices: a 4 mm nodule that touches two slices is not "10 mm tall"; a really big mark is still refused
    thick = Fake(zooms=(0.8, 0.8, 5.0))
    nodule = box((10, 15), (10, 15), (10, 12))
    thick.ct[nodule] = 0
    assert marks.clean(nodule, item("lesion", "a nodule of 4 mm", size=4.0), thick)[1] == "shown"
    assert "size" in marks.clean(box((10, 15), (10, 15), (10, 16)), item("lesion", "a nodule of 4 mm", size=4.0), thick)[1]
    print("PASSED mark rules: neighbour organ, overlap, air cyst, fluid, thick slices")


if __name__ == "__main__":
    main()
