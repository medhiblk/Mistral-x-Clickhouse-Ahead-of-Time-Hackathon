# Slides Art Direction — Mistral Block × Fissure × Optimus Prime Easter Egg

**MANDATORY FOR ALL FUTURE SLIDE REFACTORS & 20-MINUTE AUTO-REFRESHES (`scripts/refresh_slides_cycle.sh`):**

## 1. Visual Identity (Mistral AI Editorial Block System)
- **Palette:**
  - Obsidian Black: `#0E0E10` (Hero slide, code blocks, sharp brutalist borders, dark accents)
  - Warm Editorial Cream: `#FFFAEB` (Content slide canvas — warm Mistral paper feel, never cold generic corporate blue/gray!)
  - Mistral 5-Step Pixel Gradient:
    - Yellow `#FFD800` → Gold `#FFAF00` → Orange `#FF8205` → Vermilion `#FA500F` → Crimson `#E10500`
  - ISA-101 Operational Signals:
    - `VETO` Red: `#E10500` on `#FEF2F2`
    - `GO` Amber: `#FF8205` on `#FFF7ED`
    - `SAFE / WIN` Emerald: `#059669` on `#ECFDF5`
- **Geometry & Blocks:**
  - **Sharp brutalist-editorial blocks** (`rounded corners=0pt` or `1pt`, bold `1pt` obsidian frames, stepped Mistral pixel-block header stripes, hard drop-offset pixel shadows in obsidian/orange instead of generic soft shadows).
  - High contrast, generous breathing room, crisp Helvetica Neue + Menlo typography.

## 2. "Fissure" Motif (Catching the Crack Ahead of Time)
- Represent tail-risk peaks (4CP spikes, sudden heatwaves, grid fractures) with a **stepped geometric pixel fissure / fault-line** accent along slide margins or diagrams.
- Connects visually to the core narrative: *"The median looks intact — Timestral spots the fissure in the upper tail before the grid cracks."*

## 3. Subtle "Optimus Prime / Transformers" Easter Egg (Team Theme)
- Keep it clever, editorial, and subtle (never childish):
  - Hero visual (`slides/assets/hero_optimus_mistral.jpg`) features a minimalist Mistral pixel-block Optimus Prime crest/visor silhouette deflecting the orange grid fissure.
  - Visual callout (`slides/assets/grid_fissure_gpu.jpg`) uses angular Transformer-inspired shield facets separating the cracking grid from protected GPU racks.
  - Tasteful copy nods: *"More Than Meets The Median"* (hero/problem), *"Transformer-Powered Grid Shield"* (Timestral-209M + Mistral Large 4), *"Roll Out (Only After Human Sign-Off)"* (HITL sandbox).

## 4. Images & Offline Compilation Rules
- Always keep real embedded images (`slides/assets/hero_optimus_mistral.jpg`, `slides/assets/grid_fissure_gpu.jpg`) via `\includegraphics`.
- Always compile offline with `tectonic -C slides/coupe_les_gpu.tex` (Helvetica Neue + Menlo via `fontspec`, zero overfull boxes).
- Never drop `docs/RESEARCH_4CP.md §7` epistemic rules (editable tariff/cost hypotheses, honest 74.3% `q10–q90` coverage, PUCT Project 58000 12CP regime-agnostic note, zero refuted claims).
