#!/usr/bin/env bash
# 20-minute automated slide + Google Drive + Google Doc refresh cycle.
set -euo pipefail

REPO_DIR="/Users/zygfried/code/hack/aheadoftime/Mistral-x-Clickhouse-Ahead-of-Time-Hackathon"
cd "$REPO_DIR"

echo "==> [1/5] Pull latest GitHub commits"
git fetch --all
git pull --rebase origin main || true

echo "==> [2/5] Optional Claude polish (with 60s timeout & fallback)"
TMP_TEX="$(mktemp /tmp/coupe_les_gpu_XXXX.tex)"
if python3 - <<'PY' | gtimeout 60 claude -p --tools "" --output-format text > "$TMP_TEX" 2>/dev/null || true
import subprocess
from pathlib import Path

log = subprocess.check_output(["git", "log", "-n", "8", "--oneline"], text=True)
readme = Path("README.md").read_text()[:5500]
res_sec7 = Path("docs/RESEARCH_4CP.md").read_text()[-2600:]
art_dir = Path("slides/ART_DIRECTION.md").read_text() if Path("slides/ART_DIRECTION.md").exists() else ""
cur_tex = Path("slides/coupe_les_gpu.tex").read_text() if Path("slides/coupe_les_gpu.tex").exists() else ""

print(f"""Output ONLY raw, complete, immediately compilable LaTeX Beamer source code (start with \\documentclass and end with \\end{{document}}, NO markdown fences, NO extra text).

Update the existing slides/coupe_les_gpu.tex below to reflect any newly landed real metrics, commits, Langfuse trace links, or cross-check fixes from the repository.
STRICTLY FOLLOW slides/ART_DIRECTION.md: Mistral AI pixel-block geometric brand identity (#0E0E10 obsidian, #FFFAEB warm cream, 5-step Mistral pixel gradient #FFD800->#E10500), fissure/fracture visual motif, subtle Optimus Prime / Transformers easter egg, sharp brutalist blocks, AND preserve all embedded images (slides/assets/hero_optimus_mistral.png, slides/assets/grid_fissure_gpu.png).
Keep fontspec (Helvetica Neue + Menlo), 16:9 TikZ diagrams, PGFPlots charts, and zero-overflow layout so `tectonic -C` compiles offline cleanly.
Never include refuted claims from docs/RESEARCH_4CP.md. Label unverified tariffs/costs explicitly as editable parameters.

--- ART DIRECTION (MANDATORY) ---
{art_dir}

--- RECENT COMMITS ---
{log}

--- README ---
{readme}

--- RESEARCH_4CP §7 ---
{res_sec7}

--- CURRENT slides/coupe_les_gpu.tex ---
{cur_tex}
""")
PY
then
  # Strip accidental markdown code fences & validate with tectonic -C before replacing
  python3 - "$TMP_TEX" <<'PY'
import shutil, subprocess, sys
from pathlib import Path
p = Path(sys.argv[1])
txt = p.read_text(encoding="utf-8", errors="ignore").strip()
if txt.startswith("```"):
    lines = txt.splitlines()[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    txt = "\n".join(lines).strip()
if "\\documentclass" in txt and "\\end{document}" in txt:
    txt = txt[txt.index("\\documentclass"):txt.rindex("\\end{document}") + len("\\end{document}")]
    cand = Path("slides/_candidate.tex")
    cand.write_text(txt + "\n", encoding="utf-8")
    res = subprocess.run(["tectonic", "-C", str(cand)], capture_output=True, text=True)
    if res.returncode == 0:
        shutil.move(str(cand), "slides/coupe_les_gpu.tex")
        Path("slides/_candidate.pdf").unlink(missing_ok=True)
        print("Applied Claude slide refresh cleanly.")
    else:
        cand.unlink(missing_ok=True)
        Path("slides/_candidate.pdf").unlink(missing_ok=True)
        print("Candidate LaTeX failed tectonic -C; kept previous slides/coupe_les_gpu.tex.")
else:
    print("Claude refresh skipped/timed out; keeping verified slides/coupe_les_gpu.tex.")
PY
fi
rm -f "$TMP_TEX"

echo "==> [3/5] Compile LaTeX offline with tectonic -C & rebuild editable PPTX/Google Slides"
tectonic -C slides/coupe_les_gpu.tex
pdfinfo slides/coupe_les_gpu.pdf | grep -E 'Pages|Page size'
.venv/bin/python scripts/build_pptx_slides.py

echo "==> [4/5] Sync Google Slides + PDF + Editable Google Doc (preserving team notes) via gws"
python3 scripts/sync_slides_gws.py

echo "==> [5/5] Commit and push updated slides to GitHub (if changed)"
git add slides/coupe_les_gpu.tex slides/coupe_les_gpu.pdf slides/coupe_les_gpu.pptx slides/gws_links.json slides/ART_DIRECTION.md slides/assets/ scripts/build_pptx_slides.py scripts/sync_slides_gws.py scripts/refresh_slides_cycle.sh
if ! git diff --cached --quiet; then
  git commit -m "docs: refresh LaTeX Beamer slides and Google Drive links from latest metrics"
  git pull --rebase origin main
  git push origin main
  echo "Pushed refreshed slides to origin/main."
else
  echo "No slide changes to push."
fi
