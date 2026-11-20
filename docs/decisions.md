# Project Decisions & Benchmark Log

## 2026-11-20 — Phase 0 (Setup, Benchmark, Gate A)

### Environment & Hardware Verified
- **Machine:** MacBook Air, Apple M5, 16 GB unified memory (`arm64`), fanless.
- **Python:** conda env `ct` (`/opt/miniconda3/envs/ct/bin/python`, Python 3.11.18, native `arm64`).
- **Key verified library behavior (read from installed sources):**
  - `TotalSegmentator==2.18.0`: `select_device("gpu")` falls back to `cpu` on macOS when CUDA is absent. Must pass `device="mps"` explicitly (with `PYTORCH_ENABLE_MPS_FALLBACK=1`) to run on Apple Silicon GPU.
  - `mlx-vlm==0.7.11`: `load`, `utils.get_model_path`, `utils.load_config`, `prompt_utils.apply_chat_template`, `generate` verified; `GenerationResult` reports `prompt_tokens`, `generation_tokens`, `prompt_tps`, `generation_tps`, and `peak_memory`.
  - Model: `mlx-community/medgemma-1.5-4b-it-4bit` (publicly accessible, non-gated 4-bit MLX quantization of MedGemma 1.5 4B).

### Benchmark Results (`amos_0155.nii.gz`: 512×512×131, spacing 0.866×0.866×5.0 mm)
Each stage ran in a separate subprocess (`scripts/benchmark.py`, output in `data/processed/p0_benchmark.json`). TotalSegmentator and MedGemma were never loaded simultaneously.

| Stage | Config | Wall Time (s) | Throughput | Peak RSS (GB) | MLX Peak (GB) |
|---|---|---:|---|---:|---:|
| Segmentation (`fast`) | `fast=True` (3mm), `device="mps"`, `ml=True` | **22.33** | — | 3.490 | — |
| Segmentation (`full`) | `fast=False` (1.5mm), `device="mps"`, `ml=True` | **201.47** | — | 6.055 | — |
| MedGemma load | `mlx-community/medgemma-1.5-4b-it-4bit` | **1.47** | — | — | — |
| MedGemma text-only | 62 prompt → 55 gen tok, `temp=0.0` | **2.99** | 54.81 tok/s | 3.736 | 3.239 |
| MedGemma vision (4 slices) | 1076 prompt → 47 gen tok, 4 axial slices, `temp=0.0` | **5.16** | 51.96 tok/s (257.3 prompt tok/s) | 3.736 | 4.545 |

### Gate A Decision: **PASS** (using Fallback 1)
- **Segmentation choice:** Use **TotalSegmentator `fast=True` (3mm) on `device="mps"`** as the default live pipeline mode. Full 1.5mm mode (`201.47s`) exceeds the 1–2 min requirement; `fast` mode finishes in **22.33s** with `3.49 GB` peak RSS, leaving plenty of headroom for preprocessing and report findings extraction to finish an unseen scan in ~35–45s total.
- In P2/P6, we will measure Dice on AMOS2 ground-truth labels for `fast=True` (and optionally compare a small sample against `full` for the poster).

### Architecture & Stack Decisions (aligned with `Talk_to_Your_CT_FAU_v4.pdf`)
1. **Frontend:** Start with **plain HTML + JS + CSS + NiiVue** (no React/TypeScript/Vite build step for now; lower overhead and faster iteration). Can migrate to React + TypeScript + Vite later if needed.
2. **Region-change-gated multimodal routing:** Match Slide 3 ("Fetch cached CT ROI only when needed"):
   - Only extract and pass CT ROI image slices to MedGemma when the user **changes the selected CT region** (organ/ROI).
   - When continuing to chat about the **same** selected region, send text + session context only (report sentences/findings + recent chat turns/summary).
   - Benchmark confirms this keeps same-region follow-up turns fast (~3.0s, 3.24 GB MLX peak) while region-switch vision turns remain interactive (~5.2s for 4 slices, 4.55 GB MLX peak).
3. **Safety observation from P0 sample output:** Unprompted MedGemma used the word `"harmless"` for a renal cyst — confirming that strict wording guardrails (`docs/safety_rules.md`) are required in P3.
4. **Telemetry note:** `~/.totalsegmentator/config.json` currently has `"send_usage_stats": true`; set to `false` to enforce zero telemetry.

---

## 2026-11-20 — Phase 1 (Lightweight CT Preprocessing, Session Store, Report Extraction)

### Fact-Checked Preprocessing Scope
- Verified in installed `TotalSegmentator==2.18.0` (`nnunet.py`) and `@niivue/niivue==0.69.0` (`index.d.ts`) that both handle spacing resampling and HU windowing internally.
- Therefore `backend/app/ct/preprocess.py` deliberately skips resampling and HU normalization, performing only:
  1. 3D shape, positive spacing, finite-value, and HU range sanity checks (catches shifted/broken unseen clinical CTs early).
  2. One-time canonicalization to `RAS` (`nibabel.as_closest_canonical`) so `ct.nii.gz`, `seg.nii.gz`, `organ_index.py`, NiiVue clicks, and MedGemma ROI slices share one consistent grid.
  3. Safe `float32 -> int16` storage (never allocates `float64`).
- HU windowing and ROI cropping happen only dynamically in NiiVue display and when extracting ROI slices for MedGemma on region change.

### Measured Phase 1 Timings (3 AMOS cases via `tests/test_p1_pipeline.py`)
| Case | Shape | Spacing (mm) | Orientation | Preprocess (s) | Sentences |
|---|---|---|---|---:|---|
| `amos_0155` | 512×512×131 | 0.866×0.866×5.0 | `LAS -> RAS` | **0.653** | 21 (9 chest, 7 abdomen, 5 pelvis) |
| `amos_0001` | 768×768×90 | 0.570×0.570×5.0 | `LAS -> RAS` | **1.080** | 11 (7 abdomen, 4 pelvis) |
| `amos_0004` | 512×512×78 | 0.782×0.782×5.0 | `LAS -> RAS` | **0.364** | 10 (9 abdomen, 1 pelvis) |

- Visual orientation sanity PNGs (`data/processed/p1_sanity/*_orientation.png`) verified anatomically: liver on viewer's left (`R`), spine posterior (`P`), superior on top (`S`).

