Project: Talk to Your CT. Local-only medical report chat with organ highlight in a CT viewer.
Machine: MacBook Air M5, 16 GB RAM. Never load TotalSegmentator and MedGemma at the same time.
Python environment: conda env `ct` (`/opt/miniconda3/envs/ct/bin/python`, native arm64 Python 3.11).
Frontend: plain HTML + JS + CSS + NiiVue (may move to React + TypeScript + Vite later).
Multimodal routing: only pass CT ROI image slices to MedGemma when the user changes the selected CT region; when continuing to chat about the same selected region, send text + session context only.

Rules
1. Work in small steps. One task per request. Show the plan before editing many files.
2. Pin all dependency versions in requirements.txt after they work.
3. Every module gets a small test or a runnable script with a printed result.
4. Never invent APIs. If unsure about a library (NiiVue, mlx-vlm, TotalSegmentator), read the installed
   package source or docs first and say what you verified.
5. Never send data anywhere. No cloud APIs. No telemetry. Do not read data/clinical_private/.
6. All medical wording must follow docs/safety_rules.md.
7. Log timings (seconds) and peak memory for every pipeline stage into timings.json.
8. Keep code simple and readable. No frameworks I did not ask for.
9. Commit after each working step with a clear message.
