# Data Card — AMOS-MM & AMOS2

Local datasets verified under `data/raw/` (gitignored). All cases here are public AMOS data used for development and evaluation; any hidden clinical case must stay in `data/clinical_private/` and never be committed or sent externally.

## 1. AMOS-MM (`data/raw/AMOS-MM/`)
- **Format:** 3D CT NIfTI volumes (`.nii.gz`) paired with structured English radiology reports (`report_generation_train_val.json`) and VQA pairs (`vqa_train_val.json`).
- **Counts:**
  - `report_generation_train_val.json`: 1,287 training + 400 validation = 1,687 report cases (`testing`: 0).
  - Volume files on disk: 1,290 in `imagesTr/`, 400 in `imagesVa/`.
  - `vqa_train_val.json`: 1,287 training + 400 validation cases.
- **Report structure:** Nested under `labels.report.findings` with 3 anatomical sections:
  - `abdomen`: non-empty in 1,684 / 1,687 cases
  - `pelvis`: non-empty in 1,467 / 1,687 cases
  - `chest`: non-empty in 512 / 1,687 cases
- **Metadata & geometry (verified across training set & sampled headers):**
  - **Sites:** `A`, `B`
  - **Scanners (7):** Aquilion ONE, Brilliance16, Optima CT540, Optima CT660, Prisma, SIGNA HDe, SOMATOM Force
  - **Orientation (first 20 sampled):** `('L', 'A', 'S')` (nibabel axcodes) — must be canonicalized (e.g., RAS) in P1 preprocessing.
  - **In-plane sizes observed:** `512x512` and `768x768`, slice count ~51–131+ (e.g. `amos_0155`: `512x512x131`, spacing `0.866 x 0.866 x 5.0 mm`).
  - **Z-slice thickness range:** `0.6 mm` to `7.0 mm` (commonly `5.0 mm`).
  - **Voxel dtypes & HU range:** Mixed `int16` and `float32`; HU values span `-1024` (or `-2048` outside FOV padding) up to ~`+1300..+3000`. Preprocessing must clamp/flag outside-FOV values and cast consistently (never float64).

## 2. AMOS2 (`data/raw/AMOS2/amos22/`)
- **Format:** 3D CT + MRI NIfTI volumes with 15-organ ground-truth segmentation masks (`labelsTr/`, `labelsVa/`). Per `readme.md`, IDs `< 500` are CT; IDs `>= 500` are MRI (excluded for this CT-only project).
- **CT counts:** 200 training + 100 validation = 300 labeled CT scans.
- **15 labeled organs (`dataset.json`):**
  1. `spleen`, 2. `right kidney`, 3. `left kidney`, 4. `gall bladder`, 5. `esophagus`, 6. `liver`, 7. `stomach`, 8. `arota` (aorta), 9. `postcava` (IVC), 10. `pancreas`, 11. `right adrenal gland`, 12. `left adrenal gland`, 13. `duodenum`, 14. `bladder`, 15. `prostate/uterus`.
- **Overlap with AMOS-MM:** **228 CT scans** have both AMOS-MM reports and AMOS2 15-organ ground-truth masks (including `amos_0155.nii.gz`, which has all 3 report sections: chest, abdomen, pelvis). These 228 cases are the core pool for end-to-end development and P2/P6 Dice evaluation.
