<h1 align="center"><img src="assets/mascot.svg" alt="" width="44" align="absmiddle">&nbsp;Talk to Your CT</h1>

<p align="center">
  <b>Ask questions about your CT report in plain language, and see the organ or finding in a 3D viewer.<br/>
  Every model runs on one laptop. No scan, report or question leaves the computer.</b>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache%202.0-blue"></a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React-TypeScript-61DAFB?logo=react&logoColor=black">
  <img alt="Apple silicon" src="https://img.shields.io/badge/Apple%20silicon-MLX-000000?logo=apple&logoColor=white">
  <img alt="Offline" src="https://img.shields.io/badge/runs-offline-2ea44f">
</p>

<p align="center">
  <a href="https://huggingface.co/nativ-community/medgemma-2-E4B-it-4bit"><img alt="MedGemma 2 E4B model" src="https://img.shields.io/badge/%F0%9F%A4%97%20Model-MedGemma%202%20E4B-ffcc4d"></a>
  <a href="https://huggingface.co/mrokuss/VoxTell"><img alt="VoxTell model" src="https://img.shields.io/badge/%F0%9F%A4%97%20Model-VoxTell-ffcc4d"></a>
  <a href="https://huggingface.co/mlx-community/Qwen3-Embedding-4B-4bit-DWQ"><img alt="Qwen3-Embedding-4B model" src="https://img.shields.io/badge/%F0%9F%A4%97%20Model-Qwen3%20Embedding%204B-ffcc4d"></a>
  <a href="https://huggingface.co/prince-canuma/Kokoro-82M"><img alt="Kokoro-82M model" src="https://img.shields.io/badge/%F0%9F%A4%97%20Model-Kokoro%2082M-ffcc4d"></a>
  <a href="https://github.com/wasserth/TotalSegmentator"><img alt="TotalSegmentator model" src="https://img.shields.io/badge/model-TotalSegmentator-181717?logo=github"></a>
</p>

<p align="center">
  <a href="https://arxiv.org/abs/2208.05868"><img alt="TotalSegmentator paper" src="https://img.shields.io/badge/arXiv-TotalSegmentator-b31b1b"></a>
  <a href="https://arxiv.org/abs/2511.11450"><img alt="VoxTell paper" src="https://img.shields.io/badge/arXiv-VoxTell-b31b1b"></a>
  <a href="https://github.com/niivue/niivue"><img alt="NiiVue" src="https://img.shields.io/badge/viewer-NiiVue-6f42c1"></a>
</p>

https://github.com/user-attachments/assets/187cb3b1-8b82-4b97-aa77-1dbab1c585ee

<p align="center">
  <a href="https://youtu.be/BttpXIHBEBg"><b>▶ Watch the demo on YouTube</b></a><br/>
  <sub>A public scan from the AMOS dataset (Ji et al., NeurIPS 2022), processed from scratch on a MacBook Air M5. Processing is shown 8× faster; the questions and answers are in real time.</sub>
</p>

> [!IMPORTANT]
> Educational prototype, not a diagnostic or treatment tool. Built for the FAU seminar "LLM in Medicine", winter 2026/27.

## What it does

Upload a CT (`.nii` or `.nii.gz`) and its radiology report (`.txt`, `.pdf` or `.json`). After one to four minutes of processing you can:

- **Ask** about the report by typing, or hold the microphone button and speak. Answers list the report sentences they are based on; click one to see it highlighted in the full report.
- **See** the organ from the answer highlighted and zoomed in axial, coronal, sagittal and 3D views.
- **Find** single findings (a cyst, a nodule, fluid around the lungs) marked as their own spot, when the software could place them believably.
- **Read** a short summary of the report, or have answers read aloud.

While a scan is processed, the page shows each step with its time, and two small organ games fill the wait. The page has a light and a dark theme.

When something is missing, the app says so: "I could not find this in your report", "I could not mark the exact spot", or "Whole organ shown, not an exact spot".

## Architecture

<p align="center">
  <img src="assets/architecture.svg" alt="Architecture: processing a new scan (left) and answering a question (right)" width="100%">
</p>

**Processing a scan (once).** TotalSegmentator outlines 117 structures. The report is split into numbered sentences, and normal or negated statements are marked. MedGemma reads the whole report and lists the findings with their sentence ids, organ and size; code checks every item against the report. VoxTell then looks for each finding, using the report's own words, only inside a box around the right organ. A mark is shown only if its place, size and density fit what the report says. The example in the figure is AMOS scan `amos_0155`, the scan with the best organ overlap in our tests, with marks for the fluid on the right, the nodules under the pleura and the partly collapsed right lung.

**Answering a question (each turn).** Rules sort the question first. Emergencies, greetings and "show me my liver" get fixed replies without a model call. Questions about treatment or about how long someone will live start with a fixed, honest sentence before the answer. Everything else goes to MedGemma with the numbered report sentences and plain meanings from a glossary with sources. The model writes the answer; code decides what is shown:

- made-up sentence ids are dropped, and so are cited sentences about another finding or organ
- the viewer shows only the finding that was asked about, or the whole organ with a note
- reassuring absolutes ("harmless", "definitely") trigger one new attempt
- questions about cancer or seriousness end with a referral to the doctor

The heavy steps run as separate processes one after the other, so only one model is in memory at a time on a 16 GB Mac.

## Models

All models are used as released, without fine-tuning.

| Job | Model | Version used | Size | Paper |
|---|---|---|---:|---|
| Chat, summary, finding list, speech to text | MedGemma 2 E4B (Google) | [`nativ-community/medgemma-2-E4B-it-4bit`](https://huggingface.co/nativ-community/medgemma-2-E4B-it-4bit), 4-bit MLX, temperature 0, thinking off | 4.8 GB | [model card](https://huggingface.co/google/medgemma-2-E4B-it) (cites Sellergren et al., Nature Medicine 2026) |
| Organ masks | TotalSegmentator | [2.18.0](https://github.com/wasserth/TotalSegmentator), task `total`, fast 3 mm model, Apple GPU | 0.2 GB | [arXiv 2208.05868](https://arxiv.org/abs/2208.05868) |
| Finding marks | VoxTell | [`mrokuss/VoxTell`](https://huggingface.co/mrokuss/VoxTell) v1.1 weights, `voxtell` 0.1.2 | 1.7 GB | [arXiv 2511.11450](https://arxiv.org/abs/2511.11450) |
| Text encoder for VoxTell | Qwen3-Embedding-4B | [`mlx-community/Qwen3-Embedding-4B-4bit-DWQ`](https://huggingface.co/mlx-community/Qwen3-Embedding-4B-4bit-DWQ), 4-bit MLX | 2.1 GB | [arXiv 2506.05176](https://arxiv.org/abs/2506.05176) |
| Reading aloud | Kokoro-82M | [`prince-canuma/Kokoro-82M`](https://huggingface.co/prince-canuma/Kokoro-82M) via mlx-audio 0.6.4 | 0.4 GB | [model card](https://huggingface.co/hexgrad/Kokoro-82M) |

Main libraries: [MLX](https://github.com/ml-explore/mlx) 0.32 and [mlx-vlm](https://github.com/Blaizzy/mlx-vlm) 0.7.11 for MedGemma, [nnU-Net](https://github.com/MIC-DKFZ/nnUNet) and PyTorch 2.15 for TotalSegmentator and VoxTell, [FastAPI](https://fastapi.tiangolo.com/) for the server, [NiiVue](https://github.com/niivue/niivue) 0.69 for the viewer, React and Vite for the page. All versions are pinned in `requirements.txt`, `requirements-voxtell.txt` and `web/package.json`.

## Install

You need a Mac with Apple silicon, 16 GB of memory, [conda](https://docs.conda.io/) and Node.js. It was built and tested on a MacBook Air M5 (16 GB) with macOS 27.3 and Node 26.5. MLX does not run on Windows or on Intel Macs.

```bash
git clone https://github.com/miteshkumar07/Talk-to-your-CT.git
cd Talk-to-your-CT

# 1. Two Python environments. VoxTell needs other versions of numpy and MLX than the app.
conda create -n ct python=3.11 -y
conda run -n ct pip install -r requirements.txt
conda create -n voxtell python=3.12 -y
conda run -n voxtell pip install -r requirements-voxtell.txt

# 2. Models, about 9 GB. After this the app does not need the internet.
conda run -n ct hf download nativ-community/medgemma-2-E4B-it-4bit
conda run -n ct hf download mrokuss/VoxTell
conda run -n ct hf download mlx-community/Qwen3-Embedding-4B-4bit-DWQ
conda run -n ct hf download prince-canuma/Kokoro-82M
conda run -n ct totalseg_download_weights -t total_fast

# 3. Web page, and the viewer files for the first version of the page
(cd web && npm install)
(cd frontend && npm install)
```

The model licences differ (see [Licences](#licences)); read MedGemma's terms before you download it.

## Run

```bash
./scripts/start.sh
```

Open <http://localhost:8000>, choose **New scan**, and add the CT and its report. If conda is not in `/opt/miniconda3`, say where the two environments are:

```bash
CT_ENV_BIN=~/miniconda3/envs/ct/bin \
VOXTELL_PYTHON=~/miniconda3/envs/voxtell/bin/python ./scripts/start.sh
```

`PORT=8001 ./scripts/start.sh` uses another port. Without VoxTell the app still works and highlights whole organs only.

<details>
<summary><b>The demo button</b></summary>

"Try the demo" needs three files from AMOS that are not in this repository. The CT and the reports are in AMOS-MM ([AMOS page](https://era-ai-biomed.github.io/amos/dataset.html)), the organ labels are in AMOS22 ([Zenodo](https://zenodo.org/records/7262581)). Put them here:

```
data/raw/AMOS-MM/imagesVa/amos_0155.nii.gz                  the CT
data/raw/AMOS-MM/report_generation_train_val.json           the reports
data/raw/AMOS2/amos22/labelsVa/amos_0155.nii.gz             the organ labels
```

Each click deletes the earlier `amos_0155` result and processes the scan again.
</details>

The report has to be in English. Headings such as Chest, Abdomen, Pelvis and Impression help but are not required. Close other large programs while a scan is processed; with little free memory VoxTell gets much slower.

Without the web page:

```bash
conda activate ct
python scripts/run_pipeline.py --help     # process one scan
python scripts/chat_cli.py                # chat with a processed scan in the terminal
```

## Results

All numbers were measured on the MacBook Air M5 (16 GB).

**Processing time.** 44 to 228 s per scan on 20 scans, median about 104 s. Most of it is VoxTell marking the findings. Most chat answers take 4 to 7 s (median 4.6 s over 110 answers).

**Organ masks.** Dice overlap with the AMOS labels on 5 scans (1.0 is perfect):

| Organ | Mean | Median |
|---|---:|---:|
| Liver | 0.95 | 0.95 |
| Right kidney | 0.91 | 0.93 |
| Aorta | 0.89 | 0.89 |
| Spleen | 0.88 | 0.93 |
| Stomach | 0.86 | 0.90 |
| Bladder | 0.77 | 0.80 |
| Left kidney | 0.77 | 0.93 |
| Gallbladder | 0.66 | 0.66 |
| Pancreas | 0.53 | 0.71 |
| Duodenum | 0.40 | 0.49 |

Single scans pull some means down. In `amos_0005` the dataset's left-kidney label is about ten times the size of a kidney (left kidney 0.13), and in `amos_0006` the pancreas and duodenum masks do not overlap the labels at all (0.00).

**Finding list.** On 40 unseen AMOS reports, MedGemma's checked list found more findings than word rules alone (F1 0.78 against 0.67). If MedGemma fails, the word rules make the list.

**Marked findings.** Over 18 processed scans, VoxTell tried to mark 59 findings and the app showed a mark for 30 of them. Shown does not mean correct. On 5 chest scans with outlined findings (ReXGroundingCT):

- fluid around the lungs: Dice 0.74 (one scan)
- nodules: 0.53 and 0.28 for two single nodules; on the other three scans the mark was wrong or missing
- collapsed lung tissue: 0.45 on one scan; on the others a wrong mark or none
- air cyst: not found

On a sixth scan, a 3 mm nodule reached 0.78 and collapsed lung tissue 0.60. The limits of the checks were set on these same scans, so new scans may do worse.

**Chat answers.** The question sets were written by a separate LLM agent that had not seen the chat code. The app's answers were then scored blind (old and new versions shuffled) by an LLM rater. No clinician has scored them.

| 24 questions on 4 scans | Good | Small problem | Clear error | Viewer right |
|---|---:|---:|---:|---:|
| Before the question rules | 6 | 8 | 10 | 16 of 24 |
| With the question rules | 10 | 8 | 6 | 17 of 24 |

On a later set of 30 new questions on 5 new scans, the viewer showed the right place in 24 of 30 answers, and about half of the cited sentences supported the answer. Typical clear errors: the question itself is passed over, or the size of one finding is given to another.

## Limits

- Only public data was used (AMOS, CT-RATE). No clinician has checked the answers or the marks.
- MedGemma still makes mistakes. It can put a finding in the wrong organ, and small wording changes in the prompt can flip such an answer. It does not count findings: it uses the report's own words ("multiple") and the sizes the report gives.
- Many findings get no mark. The app then shows the whole organ, which can be far larger than the finding.
- Organ masks come from the fast 3 mm model. Small organs (adrenal glands, duodenum, gallbladder) are rough, and an organ deformed by a large tumour can be partly missed.
- Rules for negation, findings and organs are written for English reports.
- The web page was tested in Chrome on macOS.

## Tests

```bash
PYTHONPATH=. python -m tests.test_question          # these do not load a model
PYTHONPATH=. python -m tests.test_report_formats
cd web && npm test
```

Every file in `tests/` is a script that prints what it checked. Some need AMOS scans or processed sessions in `data/`. Two are heavy: `tests/test_p1_pipeline.py` runs the whole pipeline again on the saved sessions `amos_0155`, `amos_0001` and `amos_0004` (it replaces them), and `tests/test_voice.py` loads Kokoro and MedGemma.

`eval/` has the scripts behind most of the numbers above: `chat_heldout.py` with its question sets, `dice_eval.py` for the organs, `fx_*.py` for the finding list and `voxtell_*.py` for the marks on ReXGroundingCT.

## Project layout

```
backend/app/ct/         preprocessing, TotalSegmentator, organ index
backend/app/report/     reading reports, negation, finding plan, organ words, glossary
backend/app/findings/   VoxTell and the mark checks
backend/app/llm/        question rules, prompts, safety rules, MedGemma, summary
backend/app/voice/      speech check, read aloud
backend/app/session/    saved scans and chats
backend/app/main.py     FastAPI server
scripts/                start script, pipeline and chat in the terminal, benchmark
assets/                 pictures for this README
web/                    React + TypeScript page with the NiiVue viewer
frontend/               first version of the page, at /classic/
eval/                   evaluation scripts and question sets
tests/                  test scripts
data/                   scans, sessions, results (never committed)
```

## Licences

**Code.** The project's own code is under the [Apache License 2.0](LICENSE). Packages are installed by `pip` and `npm` and keep their own licences. Two packages used only for reading answers aloud, phonemizer-fork and espeak-ng, are GPL 3.0; anyone who passes on a bundle with them inside has to follow the GPL for that bundle, or leave them out.

**Not covered by that licence:** scans, report sentences, pictures made from scans and model weights. They keep the terms of their owners.

| Model | Licence |
|---|---|
| MedGemma 2 E4B | [Health AI Developer Foundations terms](https://developers.google.com/health-ai-developer-foundations/terms); use in the diagnosis or treatment of patients counts as clinical use |
| TotalSegmentator (`total` model) | Apache 2.0 |
| VoxTell weights | CC BY-NC-SA 4.0, no commercial use (code: Apache 2.0) |
| Qwen3-Embedding-4B, Kokoro-82M | Apache 2.0 |

| Data | Use here | Licence |
|---|---|---|
| [AMOS](https://zenodo.org/records/7262581) and [AMOS-MM](https://era-ai-biomed.github.io/amos/dataset.html), Ji et al. ([arXiv 2206.08023](https://arxiv.org/abs/2206.08023)) | development, organ Dice, pictures in this README | sources disagree (CC BY 4.0, CC BY-SA, CC BY-NC-SA); treated as non-commercial, share-alike |
| [CT-RATE](https://huggingface.co/datasets/ibrahimhamamci/CT-RATE) ([arXiv 2403.17834](https://arxiv.org/abs/2403.17834)) and [ReXGroundingCT](https://huggingface.co/datasets/rajpurkarlab/ReXGroundingCT) ([arXiv 2507.22030](https://arxiv.org/abs/2507.22030)) | testing the marks only; no scans, masks or report text from them are in this repository, only case ids in `eval/` | CC BY-NC-SA 4.0 with access terms: research and education, no passing on |

This repository has no CT volumes, complete reports or model weights. It has pictures made from two AMOS scans (`assets/`, `web/src/assets/landing/`) and some sentences from AMOS-MM reports in `tests/`, `eval/` and on the start page.

Uploaded scans stay in `data/` on your computer. The server listens on this computer only, the models are loaded offline, and TotalSegmentator's usage statistics are switched off.

## Acknowledgements

Ji et al., "AMOS: A Large-Scale Abdominal Multi-Organ Benchmark for Versatile Medical Image Segmentation", NeurIPS 2022. Thanks to the authors of MedGemma, TotalSegmentator, VoxTell, Qwen3-Embedding, Kokoro, NiiVue and MLX for releasing their work.
