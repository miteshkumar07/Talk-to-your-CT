"""Findings stage: report -> plan -> VoxTell marks -> keep only believable marks -> findings.nii.gz + findings.json.

Organs come from TotalSegmentator (seg.nii.gz). Spots (cysts, nodules, bulla, stones, pouch) come from VoxTell,
searched only in a box around the spot's organs, with two prompts per spot (the report's words + a short name).
A mark that fails a check is NOT shown: the card says "I could not mark the exact spot" and shows the organ.

VoxTell and its text model (Qwen3-Embedding) live in the `voxtell` conda env (Python 3.12) and run as child
processes, one after the other, so their memory is freed before MedGemma is used. If anything fails, the session
still opens: every spot is reported as "could not mark".

    PYTHONPATH=. python -m backend.app.findings.marks <session_id>     # rerun the stage on a finished session
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import nibabel as nib
import numpy as np
from scipy import ndimage as ndi

from backend.app.report.finding_plan import impression_only, link_impression, plan_findings
from backend.app.report.llm_findings import load_answer, to_plan
from backend.app.report.organ_vocab import find_organ_mentions

ROOT = Path(__file__).resolve().parents[3]
VOXTELL_PY = os.environ.get("VOXTELL_PYTHON", "/opt/miniconda3/envs/voxtell/bin/python")
TIMEOUT_S = int(os.environ.get("VOXTELL_TIMEOUT_S", "420"))
GROUP_S = 90  # time per organ group; marks finished before a time limit are kept
NOT_MARKED = "I could not mark the exact spot"

SMALL_WORDS = r"punctate|point-like|tiny|small|miliary"
SMALL_CAP_MM = 15  # no size in the report but "small/punctate": the biggest part may be at most this long
TINY = r"millimet|" + SMALL_WORDS
LIMITED = r"subsegment|linear|band|plate|mild|minimal|focal|slight|small"  # collapsed tissue that is no whole lobe
LIMITED_CAP_MM = 80
BIG_BULLA_MM, DARKER_HU = 20, 40  # a bulla this long must be darker than its lobe, else the mark is ordinary lung
MIN_LEFT = 0.2  # share of VoxTell's mark near the organ that must pass the checks; a smaller rest is not the finding
# "nodules" or "on the right and on the left" means more than one, too
MANY_WORDS = (r"multiple|several|a few|some|many|both|bilateral|scattered|\bright\b[^.;]*\band\b[^.;]*\bleft\b|\bleft\b[^.;]*\band\b[^.;]*\bright\b"
              r"|\b(?:nodules|cysts|stones|calculi|lesions|masses|bullae|foci|spots|opacities|metastases|lumps|shadows)\b")
FLUID = ("fluid", "heart fluid")
MAX_HOLE_MM2 = 30  # larger holes in a fluid mark are real: fluid lies around the heart or the lung


# ---------------------------------------------------------------- plan
def make_plan(sentences: list[dict], impression: dict, organs: dict, llm: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Plan items (only organs found in this scan) + cards (impression first). Spots get two VoxTell prompts.
    llm: MedGemma's saved answer (report_findings_llm.json); without it the word rules make the plan."""
    plan = plan_findings(sentences)
    plan += impression_only(impression, plan)
    if llm is not None:
        mine = to_plan(llm["items"], sentences, impression, plan)
        if any(it.get("source") == "medgemma" for it in mine) or not plan:  # nothing usable from MedGemma: the rules stay
            plan = mine
        else:
            llm["unused"] = "no usable item"
    for it in plan:
        it["organs"] = [k for k in it["organs"] if k in organs]
        if it["kind"] == "focal":
            words = with_place(it["text"].replace(" / ", ", ").strip().rstrip("."), it["organs"], organs)
            # the report's words first; for fluid the short name, which marked effusions better
            order = [it["prompt"], words] if it["name"] == "fluid" else [words, it["prompt"]]
            it["prompts"] = list(dict.fromkeys(order))
    return plan, link_impression(impression, plan)


SEEN = re.compile(r"\s+(?:is|are|was|were|can be|could be|may be)\s+(?:\w+ly\s+)?(?:seen|observed|found|noted|detected|visible|identified|present|visuali[sz]ed)\b.*", re.I)


def with_place(words: str, keys: list[str], organs: dict) -> str:
    """The report's words for VoxTell, always with the organ. The plan cuts long sentences, and "multiple cystic lesions are seen in
    the parenchyma" made VoxTell mark the gallbladder, while "... in the liver" found the liver cysts."""
    if not keys or find_organ_mentions(words):
        return words
    sides = {k.rsplit("_", 1)[-1] for k in keys} & {"left", "right"}
    if all(k.startswith("lung") for k in keys):
        place = f"the {sides.pop()} lung" if len(sides) == 1 else "both lungs"
    else:
        place = " and ".join(f"the {organs.get(k, {}).get('display_name', k.replace('_', ' ')).lower()}" for k in keys[:2])
    short = SEEN.sub("", words)
    return f"{short if len(short.split()) > 1 else words} in {place}"


# ---------------------------------------------------------------- checks on one VoxTell mark
class Scan:
    """CT, organ masks and voxel size of one session, for the checks."""

    def __init__(self, ct_path: Path, seg_path: Path, organs: dict):
        img = nib.load(str(ct_path))
        self.ct = np.asanyarray(img.dataobj)
        self.seg = np.asanyarray(nib.load(str(seg_path)).dataobj)
        self.organs = organs
        self.zooms = tuple(float(z) for z in img.header.get_zooms()[:3])
        self.affine = img.affine
        self.ml = float(np.prod(self.zooms)) / 1000

    def organ_mask(self, keys: list[str]) -> np.ndarray:
        return np.isin(self.seg, [self.organs[k]["label_id"] for k in keys if k in self.organs])

    def box_around(self, keys: list[str], margin_mm: float = 25) -> list[list[int]]:
        b = np.array([self.organs[k]["bbox_vox"] for k in keys])  # end inclusive
        m = np.ceil(margin_mm / np.array(self.zooms)).astype(int)
        return [np.maximum(b[:, 0].min(0) - m, 0).tolist(), np.minimum(b[:, 1].max(0) + 1 + m, self.ct.shape).tolist()]

    def near(self, organ: np.ndarray, reach_mm: float) -> np.ndarray:
        """Voxels within reach_mm of the organ, in 3D millimetres (works across thick slices)."""
        m = np.ceil(reach_mm / np.array(self.zooms)).astype(int) + 1
        q = np.argwhere(organ)
        lo, hi = np.maximum(q.min(0) - m, 0), np.minimum(q.max(0) + m + 1, organ.shape)
        box = tuple(slice(a, b) for a, b in zip(lo, hi))
        out = np.zeros_like(organ)
        out[box] = ndi.distance_transform_edt(~organ[box], sampling=self.zooms) <= reach_mm
        return out

    def longest_mm(self, part: np.ndarray, at_least: bool = False) -> float:
        """Longest side. at_least: without the part that thick slices add: a 4 mm nodule that touches two 5 mm slices looks 10 mm
        tall but may reach only a little into each, so the slice direction counts one slice less."""
        s = ndi.find_objects(part.astype(np.uint8))[0]
        n = [a.stop - a.start for a in s]
        return max((k - 1 if at_least and z > 2 and k > 1 else k) * z for k, z in zip(n, self.zooms))


METAL = re.compile(r"\bmetal\w*|\bclips?\b|\bstents?\b|\bsurgical (?:staples?|sutures?)\b|\bprosthe\w*", re.I)
METAL_HU = 300  # metal is far brighter than any soft tissue, also when its voxels are mixed with it


def density_ok(name: str, hu: np.ndarray, organ_median: float, tiny: bool = False) -> bool:
    """What the finding is made of must fit the CT numbers (HU) of the mark.

    cyst / pouch: fluid, so almost no fat or gas (< -50 HU) and darker than its organ.
    bulla: air (median below -500 HU).   lung lesion: tissue, not lung air (median above -500 HU).
    stone: dense (median above 150 HU).  A wrong "pouch" mark on bowel had 39% fat/gas; real liver and kidney
    cyst marks had none.
    """
    med = float(np.median(hu))
    if name in ("cyst", "diverticulum"):
        return (hu < -50).mean() <= 0.2 and (name == "diverticulum" or med < organ_median)
    if name == "bulla":
        return med < -500
    if name == "atelectasis":  # partly collapsed lung still holds some air (about -700 HU); healthy lung is about -850
        return med > -750
    if name in ("lung lesion", "lesion"):  # in a nodule of a few mm, most voxels are mixed with air (true nodules: -479 to -512)
        return med > (-650 if tiny and name == "lung lesion" else -500)
    if name == "stone":
        return med > 150
    return True


def fill_small_holes(sl: np.ndarray, max_voxels: int) -> np.ndarray:
    holes, n = ndi.label(ndi.binary_fill_holes(sl) & ~sl)
    if not n:
        return sl
    size = np.bincount(holes.ravel())
    return sl | np.isin(holes, np.flatnonzero(size <= max_voxels)) & (holes > 0)


def smooth(m: np.ndarray, min_voxels: int = 10, max_hole: int | None = None) -> np.ndarray:
    """Tidy a kept mark for display: remove 1-voxel dust at the edge (opening in-plane only, slices can be 5 mm),
    fill holes slice by slice (max_hole: only holes up to so many voxels), drop specks below min_voxels. VoxTell's raw edge is speckled where it is unsure."""
    out = ndi.binary_opening(m, structure=np.ones((3, 3, 1), bool))
    for z in np.flatnonzero(out.any(axis=(0, 1))):
        out[:, :, z] = ndi.binary_fill_holes(out[:, :, z]) if max_hole is None else fill_small_holes(out[:, :, z], max_hole)
    lab, n = ndi.label(out)
    if n:
        sizes = np.bincount(lab.ravel())
        out = np.isin(lab, np.flatnonzero(sizes >= min_voxels)[1:]) if (sizes[1:] >= min_voxels).any() else out
    return out if out.any() else m  # a tiny real spot (a few voxels) is kept as it was


def clean(raw: np.ndarray, it: dict, scan: Scan) -> tuple[np.ndarray, str]:
    """Keep the believable part of one VoxTell mark, or return an empty mask and the reason."""
    if not raw.any():
        return raw, "VoxTell marked nothing"
    organ = scan.organ_mask(it["organs"])
    pouch = it["name"] == "diverticulum"  # a pouch sits NEXT TO the bladder
    near = scan.near(organ, 25 if pouch else 10)
    organ_median = float(np.median(scan.ct[organ])) if organ.any() else 0.0
    lab, n = ndi.label(raw)
    keep = np.zeros_like(raw)
    sizes = np.bincount(lab.ravel(), minlength=n + 1)
    in_near = np.bincount(lab[near], minlength=n + 1)  # voxels of each part near the organ
    # a cyst in the lung is filled with air, like a bulla
    kind = "bulla" if it["name"] == "cyst" and all(k.startswith("lung") for k in it["organs"]) else it["name"]
    tiny = it["size_mm"] <= 10 if it["size_mm"] else bool(re.search(TINY, it["text"], re.I))
    own, elsewhere = [scan.organs[k]["label_id"] for k in it["organs"] if k in scan.organs], False
    for i, box in enumerate(ndi.find_objects(lab), start=1):  # each part inside its own small box (fast)
        if in_near[i] / sizes[i] < (0.2 if pouch else 0.5):
            continue
        part = lab[box] == i
        if it["name"] in ("cyst", "lesion"):  # not for stones: a gallbladder can be labelled "colon" by the organ model
            inside = scan.seg[box][part]
            if (~np.isin(inside, own) & (inside > 0)).mean() > 0.5:
                elsewhere = True
                continue
        if METAL.search(it["text"]) and float(np.median(scan.ct[box][part])) < METAL_HU:
            continue  # a "metallic shadow" mark at soft-tissue density is not the metal
        if density_ok(kind, scan.ct[box][part], organ_median, tiny):
            keep[box] |= part
    if not keep.any():
        return keep, "it marked a neighbouring organ" if elsewhere else "nothing believable in the right place"
    if not elsewhere and keep.sum() < MIN_LEFT * in_near[1:].sum():
        return np.zeros_like(raw), "only a small rest of the mark is believable"
    lab, n = ndi.label(keep)
    spread = it["name"] == "atelectasis"  # bands and patches, up to a whole lobe: no single round spot
    if n > 1 and not spread and it["name"] not in FLUID and not re.search(MANY_WORDS, it["text"], re.I):  # "a cystic pouch": one thing -> the biggest part
        keep = lab == int(np.bincount(lab.ravel())[1:].argmax()) + 1
    if it["name"] != "fluid" and not spread:
        for k in it["organs"]:  # each organ alone: 55% of one kidney must not hide in "both kidneys"
            o = scan.organ_mask([k])
            if (keep & o).sum() / max(o.sum(), 1) > 0.3:
                return np.zeros_like(raw), f"it marked the {k.replace('_', ' ')}, not a spot"
    lab, n = ndi.label(keep)
    biggest = lab == int(np.bincount(lab.ravel())[1:].argmax()) + 1
    big_mm, least_mm = scan.longest_mm(biggest), scan.longest_mm(biggest, at_least=True)
    if it["size_mm"] and it["name"] not in FLUID and not spread and (big_mm < 0.5 * it["size_mm"] or least_mm > max(2 * it["size_mm"], it["size_mm"] + 5)):
        # 0.5-2x the reported size, with at least 5 mm of room, because a few voxels more double a 3 mm nodule. Not for
        # fluid or collapsed lung: "60 mm" of an effusion is its depth, not its length.
        return np.zeros_like(raw), f"size does not fit ({big_mm:.0f} mm, report {it['size_mm']:.0f} mm)"
    if kind == "bulla" and big_mm > BIG_BULLA_MM and float(np.median(scan.ct[keep])) > organ_median - DARKER_HU:
        return np.zeros_like(raw), "it marked ordinary lung, not a bulla"
    if spread and re.search(LIMITED, it["text"], re.I) and big_mm > LIMITED_CAP_MM:
        return np.zeros_like(raw), f"too big ({big_mm:.0f} mm) for a limited area"
    if not it["size_mm"] and not spread and re.search(SMALL_WORDS, it["text"], re.I) and big_mm > SMALL_CAP_MM:  # "small" findings with no size: cap the mark
        return np.zeros_like(raw), f"too big ({big_mm:.0f} mm) for 'small/punctate'"
    return keep, "shown"


def combine(marks: dict[int, np.ndarray], plan: list[dict], scan: Scan) -> np.ndarray:
    """One label file for all marks (label = plan index + 1). Where two overlap the smaller one is drawn on top, so that a nodule
    inside an effusion stays visible. Volume, parts and centre are measured on what is really drawn."""
    labels = np.zeros(scan.ct.shape, np.uint8)
    for i in sorted(marks, key=lambda i: -int(marks[i].sum())):
        labels[marks[i]] = i + 1
    for i, m in marks.items():
        drawn = labels == i + 1
        if drawn.sum() < MIN_LEFT * m.sum():
            labels[drawn] = 0  # two findings with nearly the same mark: one is drawn, the other says so
            on_top = [plan[k]["name"] for k in marks if k != i and (marks[k] & m).any()]
            plan[i].update(label=None, used_prompt=None, status=f"same place as another finding ({', '.join(dict.fromkeys(on_top))})")
            continue
        lab, n = ndi.label(drawn)
        big = lab == int(np.bincount(lab.ravel())[1:].argmax()) + 1
        plan[i].update(label=i + 1, status="shown", ml=round(float(drawn.sum()) * scan.ml, 2), parts=int(n), centre_vox=centre_inside(big))
    return labels


def centre_inside(part: np.ndarray) -> list[int]:
    """The voxel of the part nearest to its centre: the middle of a ring or a curved band lies outside of it."""
    q = np.argwhere(part)
    return [int(v) for v in q[((q - q.mean(0)) ** 2).sum(1).argmin()]]


# ---------------------------------------------------------------- VoxTell (child processes, env voxtell)
def run_voxtell(plan: list[dict], scan: Scan, ct_path: Path, out: Path) -> dict:
    """Qwen vectors, then one VoxTell pass per organ group. Returns seconds per step."""
    focal = {i: it for i, it in enumerate(plan) if it["kind"] == "focal" and it["organs"]}
    out.mkdir(parents=True, exist_ok=True)
    for old in [*out.glob("spot*.nii.gz"), out / "run.json"]:
        old.unlink(missing_ok=True)  # marks of an earlier run have other numbers
    if not focal:
        return {"embed_s": 0.0, "voxtell_s": 0.0}
    vectors = out / "qwen.npz"
    t0 = time.perf_counter()
    prompts = list(dict.fromkeys(q for it in focal.values() for q in it["prompts"]))
    r = subprocess.run([VOXTELL_PY, "backend/app/findings/voxtell_embed.py", str(vectors), *prompts],
                       cwd=ROOT, capture_output=True, text=True, timeout=TIMEOUT_S)
    if r.returncode != 0:
        raise RuntimeError(f"prompt vectors failed: {r.stderr[-800:]}")
    embed_s = time.perf_counter() - t0
    lungs = tuple(k for k in scan.organs if k.startswith("lung_") and "lobe" in k)
    groups: dict[tuple, dict] = {}
    for i, it in focal.items():
        # all lung findings share ONE pass over both lungs; clean() keeps each mark in its own lobes
        key = lungs if all(k.startswith("lung_") for k in it["organs"]) else tuple(it["organs"])
        for j, q in enumerate(it["prompts"]):
            groups.setdefault(key, {})[f"spot{i}_{j}"] = q
    job = {"ct": str(ct_path), "out": str(out), "half": True,
           "groups": [{"name": ", ".join(k), "box": scan.box_around(list(k)), "prompts": g, "vectors": str(vectors)}
                      for k, g in groups.items()]}
    (out / "job.json").write_text(json.dumps(job))
    t1 = time.perf_counter()
    r = subprocess.run([VOXTELL_PY, "backend/app/findings/voxtell_run.py", str(out / "job.json")],
                       cwd=ROOT, capture_output=True, text=True, timeout=max(TIMEOUT_S, GROUP_S * len(groups)))
    if r.returncode != 0:
        raise RuntimeError(f"VoxTell failed: {r.stderr[-800:]}")
    run = json.loads((out / "run.json").read_text())
    return {"embed_s": round(embed_s, 1), "voxtell_s": round(time.perf_counter() - t1, 1),
            "voxtell_peak_rss_gb": run.get("peak_rss_gb"), "voxtell_mps_gb": run.get("mps_driver_gb")}


# ---------------------------------------------------------------- the stage
def build_findings(sdir: Path, sentences: list[dict], impression: dict, organs: dict) -> dict:
    """Write findings.nii.gz (label = plan index + 1) and findings.json (cards, items, statuses). Never raises
    for VoxTell problems: then every spot is 'could not mark'."""
    ct_path, seg_path = sdir / "ct.nii.gz", sdir / "seg.nii.gz"
    llm = load_answer(sdir)
    plan, cards = make_plan(sentences, impression, organs, llm)
    scan = Scan(ct_path, seg_path, organs)
    times, error = {}, None
    try:
        times = run_voxtell(plan, scan, ct_path, sdir / "voxtell")
    except subprocess.TimeoutExpired as e:
        error = f"time limit of {e.timeout:.0f} s reached"  # not str(e): it holds the whole command with report phrases
    except Exception as e:  # whatever VoxTell does, the scan, the organs and the report stay usable
        error = f"{type(e).__name__}: {str(e)[:300]}"
    marks: dict[int, np.ndarray] = {}
    for i, it in enumerate(plan):
        if it["kind"] != "focal" or not it["organs"]:
            continue
        it.update(label=None, status="not searched" if error else "VoxTell marked nothing", used_prompt=None)
        for j, q in enumerate(it["prompts"]):  # report words first: they win when both pass
            f = sdir / "voxtell" / f"spot{i}_{j}.nii.gz"
            if not f.exists():
                continue
            m, why = clean(np.asanyarray(nib.load(str(f)).dataobj) > 0, it, scan)
            if m.any():
                m = smooth(m, max_hole=round(MAX_HOLE_MM2 / (scan.zooms[0] * scan.zooms[1])) if it["name"] in FLUID else None)
            if j == 0 or m.any() or it["status"] in ("VoxTell marked nothing", "not searched"):  # keep the more telling reason of the two prompts
                it["status"] = why
            if m.any():
                marks[i] = m
                it["used_prompt"] = q
                break
    labels = combine(marks, plan, scan)
    nib.save(nib.Nifti1Image(labels, scan.affine), str(sdir / "findings.nii.gz"))
    for it in plan:
        if it["kind"] != "text" and it["organs"] and "centre_vox" not in it:
            it["centre_vox"] = [int(round(v)) for v in ndi.center_of_mass(scan.organ_mask(it["organs"]))]
        if it["kind"] == "focal" and it.get("label") is None:
            it["message"] = NOT_MARKED
    result = {"cards": cards, "items": plan, "error": error, "times": times, "plan_source": "medgemma" if llm and not llm.get("unused") else "rules",
              "shown": sum(1 for it in plan if it.get("label")), "spots": sum(1 for it in plan if it["kind"] == "focal" and it["organs"])}
    (sdir / "findings.json").write_text(json.dumps(result, indent=1))
    return result


if __name__ == "__main__":
    from backend.app.session.store import SessionStore

    store = SessionStore()
    sid = sys.argv[1]
    d = store.session_dir(sid)
    imp_file = d / "report_impression.json"
    t = time.perf_counter()
    res = build_findings(d, store.read_json(sid, "report_sentences.json"),
                         json.loads(imp_file.read_text()) if imp_file.exists() else {}, store.read_json(sid, "organs.json"))
    print(f"{res['shown']}/{res['spots']} spots shown in {time.perf_counter() - t:.0f} s; error: {res['error']}; times: {res['times']}")
    for c in res["cards"]:
        print(("  " if c["primary"] else "  (findings only) ") + c["title"])
        for i in c["items"]:
            it = res["items"][i]
            print(f"      {it['kind']:5s} {it['name']:14s} {it.get('status', 'organ highlighted')}"
                  + (f", {it['ml']} ml via {it['used_prompt'][:40]!r}" if it.get("label") else ""))
