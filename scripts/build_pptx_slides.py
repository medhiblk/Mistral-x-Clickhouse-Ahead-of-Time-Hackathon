#!/usr/bin/env python3
"""Build a 100% editable 16:9 PowerPoint / Google Slides deck (`slides/coupe_les_gpu.pptx`)
matching the exact Mistral AI Pixel-Block x Fissure x Optimus Prime art direction.

Upload with `gws` using `mimeType: application/vnd.google-apps.presentation` to get a
native, teammate-editable Google Slides deck.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

REPO_ROOT = Path(__file__).resolve().parent.parent
SLIDES_DIR = REPO_ROOT / "slides"
ASSETS_DIR = SLIDES_DIR / "assets"
OUT_PPTX = SLIDES_DIR / "coupe_les_gpu.pptx"
BACKTEST_PATH = REPO_ROOT / "data" / "backtest_results_2018_2020.json"

# --- Mistral Pixel-Block x Fissure Palette ---
C_OBSIDIAN = RGBColor(0x0E, 0x0E, 0x10)
C_CHARCOAL = RGBColor(0x1D, 0x1D, 0x21)
C_STEEL = RGBColor(0x52, 0x52, 0x5B)
C_CREAM = RGBColor(0xFF, 0xFA, 0xEB)
C_CREAM_BORDER = RGBColor(0xD6, 0xCE, 0xB8)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_YELLOW = RGBColor(0xFF, 0xD8, 0x00)
C_GOLD = RGBColor(0xFF, 0xAF, 0x00)
C_ORANGE = RGBColor(0xFF, 0x82, 0x05)
C_VERMILION = RGBColor(0xFA, 0x50, 0x0F)
C_CRIMSON = RGBColor(0xE1, 0x05, 0x00)
C_VETO_BG = RGBColor(0xFE, 0xF2, 0xF2)
C_SAFE_EMERALD = RGBColor(0x05, 0x96, 0x69)
C_SAFE_BG = RGBColor(0xEC, 0xFD, 0xF5)
C_AMBER_BG = RGBColor(0xFF, 0xF7, 0xED)

FONT_SANS = "Avenir Next"
FONT_MONO = "Menlo"


def _set_bg(slide: Any, color: RGBColor) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def _add_rect(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: RGBColor | None = None,
    border: RGBColor | None = None,
    border_pt: float = 1.0,
) -> Any:
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is not None:
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill
    else:
        shape.fill.background()
    if border is not None:
        shape.line.color.rgb = border
        shape.line.width = Pt(border_pt)
    else:
        shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def _add_brutalist_card(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: RGBColor,
    border: RGBColor = C_OBSIDIAN,
    shadow_color: RGBColor = C_OBSIDIAN,
    border_pt: float = 1.25,
) -> Any:
    _add_rect(slide, x + 0.05, y + 0.05, w, h, fill=shadow_color, border=None)
    return _add_rect(slide, x, y, w, h, fill=fill, border=border, border_pt=border_pt)


def _add_text(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    size: float = 12,
    bold: bool = False,
    italic: bool = False,
    color: RGBColor = C_OBSIDIAN,
    font: str = FONT_SANS,
    align: PP_ALIGN = PP_ALIGN.LEFT,
    valign: MSO_ANCHOR = MSO_ANCHOR.TOP,
) -> Any:
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = valign
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.name = font
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    return tb


def _add_bullets(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    items: list[tuple[str, str]],
    size: float = 11.5,
    lead_color: RGBColor = C_OBSIDIAN,
    body_color: RGBColor = C_OBSIDIAN,
    bullet_color: RGBColor = C_VERMILION,
    space_after: float = 6,
) -> Any:
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.02)
    tf.margin_right = Inches(0.02)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    for idx, (lead, body) in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(space_after)
        r0 = p.add_run()
        r0.text = "▸ "
        r0.font.name = FONT_SANS
        r0.font.size = Pt(size)
        r0.font.bold = True
        r0.font.color.rgb = bullet_color
        if lead:
            r1 = p.add_run()
            r1.text = lead + " "
            r1.font.name = FONT_SANS
            r1.font.size = Pt(size)
            r1.font.bold = True
            r1.font.color.rgb = lead_color
        r2 = p.add_run()
        r2.text = body
        r2.font.name = FONT_SANS
        r2.font.size = Pt(size)
        r2.font.color.rgb = body_color
    return tb


def _add_mistral_top_bar(slide: Any) -> None:
    colors = [C_YELLOW, C_GOLD, C_ORANGE, C_VERMILION, C_CRIMSON]
    seg_w = 13.333 / 5.0
    for i, col in enumerate(colors):
        _add_rect(slide, i * seg_w, 0.0, seg_w + 0.01, 0.09, fill=col)


def _add_chrome(slide: Any, title: str, page_num: int, total_pages: int = 9) -> None:
    _set_bg(slide, C_CREAM)
    _add_mistral_top_bar(slide)
    # Corner pixel mosaic top-right
    _add_rect(slide, 12.60, 0.22, 0.14, 0.14, fill=C_YELLOW)
    _add_rect(slide, 12.74, 0.22, 0.14, 0.14, fill=C_ORANGE)
    _add_rect(slide, 12.74, 0.36, 0.14, 0.14, fill=C_OBSIDIAN)
    _add_rect(slide, 12.88, 0.36, 0.14, 0.14, fill=C_CRIMSON)

    _add_text(slide, 0.55, 0.22, 11.8, 0.52, title, size=22, bold=True, color=C_OBSIDIAN)
    _add_rect(slide, 0.55, 0.80, 12.23, 0.025, fill=C_OBSIDIAN)

    # Footer
    _add_text(
        slide,
        0.55,
        7.12,
        10.5,
        0.30,
        "COUPE LES GPU  |  More Than Meets The Median  |  Track 3: Mistral AI × ClickHouse × Langfuse",
        size=9,
        bold=False,
        color=C_STEEL,
    )
    _add_text(
        slide,
        11.8,
        7.12,
        0.98,
        0.30,
        f"{page_num} / {total_pages}",
        size=9.5,
        bold=True,
        color=C_VERMILION,
        align=PP_ALIGN.RIGHT,
    )


def _prepare_cropped_fissure_img() -> Path:
    src = ASSETS_DIR / "grid_fissure_gpu.jpg"
    out = SLIDES_DIR / "_grid_fissure_cropped.jpg"
    im = Image.open(src)
    w, h = im.size
    # Trim right bleed (keep 2 clean GPU racks) and slight top/bottom margin
    cropped = im.crop((0, int(h * 0.06), int(w * 0.84), int(h * 0.94)))
    cropped.save(out, quality=92)
    return out


def build() -> Path:
    bt: dict[str, Any] = {}
    if BACKTEST_PATH.exists():
        bt = json.loads(BACKTEST_PATH.read_text(encoding="utf-8"))
    cal = bt.get("calibration", {})

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ==========================================================================
    # SLIDE 1 — HERO (OBSIDIAN x FISSURE x OPTIMUS PRIME EASTER EGG)
    # ==========================================================================
    s1 = prs.slides.add_slide(blank)
    _set_bg(s1, C_OBSIDIAN)
    hero_img = ASSETS_DIR / "hero_optimus_mistral.jpg"
    if hero_img.exists():
        s1.shapes.add_picture(str(hero_img), Inches(0), Inches(0), width=Inches(13.333), height=Inches(7.5))
    _add_mistral_top_bar(s1)

    badge = _add_rect(s1, 0.72, 0.78, 4.15, 0.36, fill=C_VERMILION)
    _add_text(s1, 0.76, 0.81, 4.08, 0.30, "MISTRAL AI × CLICKHOUSE × LANGFUSE", size=10.5, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER)

    _add_text(s1, 0.68, 1.38, 6.8, 1.40, "COUPE LES\nGPU", size=50, bold=True, color=C_WHITE)
    _add_text(s1, 0.72, 3.05, 6.6, 0.42, "MORE THAN MEETS THE MEDIAN", size=17, bold=True, color=C_YELLOW)
    _add_text(
        s1,
        0.72,
        3.58,
        6.5,
        0.95,
        "Spot the ERCOT grid fissure 48h ahead with Timestral-209M (21 quantiles),\nprescribe SLA-safe GPU curtailment with Mistral Large 4.",
        size=14,
        color=C_CREAM,
    )

    pills = [
        (0.72, 4.82, 2.35, C_ORANGE, "TIMESTRAL-209M (21Q)"),
        (3.20, 4.82, 2.05, C_GOLD, "MISTRAL LARGE 4"),
        (0.72, 5.32, 3.05, C_YELLOW, "CLICKHOUSE CLOUD (1.31M ROWS)"),
        (3.90, 5.32, 2.35, C_CRIMSON, "LANGFUSE 8 EXPERIMENTS"),
    ]
    for px, py, pw, pcol, plabel in pills:
        _add_rect(s1, px, py, pw, 0.38, fill=C_CHARCOAL, border=pcol, border_pt=1.4)
        _add_text(s1, px, py + 0.05, pw, 0.28, plabel, size=9.5, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER)

    _add_text(
        s1,
        0.72,
        6.55,
        7.5,
        0.35,
        "TRACK 3: THE PLANT ROOM  |  MEDHI · SPACESPECTRE · JOHN · DUFLOSTH  |  PARIS, DEC 5, 2026",
        size=9.5,
        color=C_CREAM_BORDER,
    )

    # ==========================================================================
    # SLIDE 2 — THE FISSURE & COST-LOSS MATH
    # ==========================================================================
    s2 = prs.slides.add_slide(blank)
    _add_chrome(s2, 'The Fissure: Why "Green Infra" Medians Miss $700k Peaks', 2)

    cropped_fissure = _prepare_cropped_fissure_img()
    _add_rect(s2, 0.55, 1.05, 6.00, 3.10, fill=C_CREAM, border=C_OBSIDIAN, border_pt=1.4)
    s2.shapes.add_picture(str(cropped_fissure), Inches(0.58), Inches(1.08), width=Inches(5.94), height=Inches(3.04))

    _add_bullets(
        s2,
        0.55,
        4.30,
        6.00,
        2.65,
        [
            ("ERCOT 4CP:", "4 summer 15-min peaks (Jun–Sep) drive grid stress and annual transmission charges for applicable tariffs."),
            ("Slide-13 Trap:", 'Median (q50) stays "green" (HTTP 200 OK) while upper-tail spikes fracture the monthly record.'),
            ("Flex 0–3 GPU Tiers (Emerald AI × Oracle, arXiv:2507.00909v1):", "Flex 0 inference untouched; Flex 1–3 batch shed (−10% to −50%)."),
        ],
        size=11.5,
    )

    # Right top obsidian math card
    _add_brutalist_card(s2, 6.85, 1.05, 5.90, 3.45, fill=C_OBSIDIAN, border=C_ORANGE, shadow_color=C_ORANGE, border_pt=1.5)
    _add_text(s2, 7.05, 1.18, 5.5, 0.32, "TRANSFORMER COST-LOSS DECISION RULE (21Q)", size=11, bold=True, color=C_YELLOW)
    _add_text(
        s2,
        7.05,
        1.58,
        5.5,
        0.60,
        "P(Load_{t+h} > running_max_mo(t))  >  c* = C_curtail / C_peak",
        size=13.5,
        bold=True,
        color=C_WHITE,
        font=FONT_MONO,
    )
    _add_bullets(
        s2,
        7.05,
        2.28,
        5.5,
        2.10,
        [
            ("", "Extract tail breach probability directly from Timestral's 21-quantile CDF."),
            ("", "Sum all 8 Texas weather zones in ClickHouse SQL first (never sum zonal q90s)."),
            ("", "Enforce an equal 18h/month cap (ISA-18.2 alarm hygiene) + 25% conservation floor."),
        ],
        size=11,
        body_color=C_CREAM,
        bullet_color=C_ORANGE,
        space_after=5,
    )

    # Right bottom editable parameters card
    _add_brutalist_card(s2, 6.85, 4.78, 5.90, 2.05, fill=C_AMBER_BG, border=C_OBSIDIAN)
    _add_text(s2, 7.05, 4.92, 5.5, 0.30, "EDITABLE MODEL PARAMETERS (RESEARCH_4CP.MD §7)", size=10.5, bold=True, color=C_VERMILION)
    _add_text(
        s2,
        7.05,
        5.28,
        5.5,
        1.45,
        "Tariff ($70,000/MW·yr ≈ $5.83/kW·mo), batch deferral cost ($250/MWh), and 40 MW ≈ 28,000 GPUs are exposed as editable UI hypotheses — never asserted as fixed utility rates. Exact savings depend on real meter drop and site contract.",
        size=11,
        color=C_OBSIDIAN,
    )

    # ==========================================================================
    # SLIDE 3 — 5-AGENT ANTI-SLOP ARCHITECTURE
    # ==========================================================================
    s3 = prs.slides.add_slide(blank)
    _add_chrome(s3, "Multi-Agent Shield: 5 Roles, Deterministic VETO & Multi-Turn Loop", 3)

    # Top row 4 agent boxes
    agents = [
        (0.55, 1.45, 2.80, C_OBSIDIAN, C_ORANGE, C_YELLOW, C_WHITE, "1. ORCHESTRATOR", "Mistral Large 4\n4-turn ReAct + 5 tools\nPlans & revises"),
        (3.65, 1.45, 2.75, C_WHITE, C_OBSIDIAN, C_OBSIDIAN, C_STEEL, "2. DATA AGENT", "ClickHouse SQL\n8-zone sum & causal\nrunning_max"),
        (6.70, 1.45, 2.75, C_WHITE, C_OBSIDIAN, C_OBSIDIAN, C_STEEL, "3. FORECAST AGENT", "Timestral-209M\n21 quantiles + causal\nOnline CQR"),
        (9.75, 1.45, 3.00, C_VETO_BG, C_CRIMSON, C_CRIMSON, C_OBSIDIAN, "4. CODE CRITIC", "3 Verdicts (Python)\nVETO / GO / ABSTAIN\nFlex 0 SLA + dup/cap"),
    ]
    for ax, ay, aw, afill, abdr, atcol, abcol, atitle, abody in agents:
        _add_brutalist_card(s3, ax, ay, aw, 1.65, fill=afill, border=abdr, border_pt=1.5)
        _add_text(s3, ax + 0.08, ay + 0.12, aw - 0.16, 0.32, atitle, size=11, bold=True, color=atcol, align=PP_ALIGN.CENTER)
        _add_text(s3, ax + 0.08, ay + 0.48, aw - 0.16, 1.08, abody, size=10.5, color=abcol, align=PP_ALIGN.CENTER)

    # Horizontal arrows between top boxes
    for arrow_x in [3.38, 6.43, 9.48]:
        _add_text(s3, arrow_x, 2.02, 0.25, 0.40, "→", size=18, bold=True, color=C_OBSIDIAN, align=PP_ALIGN.CENTER)

    # VETO feedback ribbon across top
    _add_rect(s3, 1.95, 1.00, 9.30, 0.34, fill=C_VETO_BG, border=C_CRIMSON, border_pt=1.1)
    _add_text(
        s3,
        1.95,
        1.03,
        9.30,
        0.28,
        "←  VETO LOOP (constraints_pass = 0): Critic halts Draft #1 & triggers multi-turn Mistral Large 4 safe revision  ←",
        size=9.8,
        bold=True,
        color=C_CRIMSON,
        align=PP_ALIGN.CENTER,
    )

    # Down arrow GO to HITL
    _add_text(s3, 10.65, 3.16, 1.2, 0.35, "↓ GO (=1)", size=10.5, bold=True, color=C_SAFE_EMERALD, align=PP_ALIGN.CENTER)

    # Bottom right HITL box
    _add_brutalist_card(s3, 9.75, 3.55, 3.00, 1.85, fill=C_SAFE_BG, border=C_SAFE_EMERALD, border_pt=1.5)
    _add_text(s3, 9.83, 3.68, 2.84, 0.32, "5. DRAFTER + HITL", size=11, bold=True, color=C_SAFE_EMERALD, align=PP_ALIGN.CENTER)
    _add_text(
        s3,
        9.83,
        4.04,
        2.84,
        1.25,
        "Ministral-14B + SRE L2\nNumeric guard + 21q\nSandbox sign-off locked\nunless Critic = GO\n+ RED BUTTON Pause",
        size=10.2,
        color=C_OBSIDIAN,
        align=PP_ALIGN.CENTER,
    )

    # Bottom left persistence bars (ClickHouse + Langfuse)
    _add_brutalist_card(s3, 0.55, 3.55, 8.90, 0.82, fill=C_AMBER_BG, border=C_OBSIDIAN)
    _add_text(
        s3,
        0.72,
        3.75,
        8.55,
        0.45,
        "CLICKHOUSE CLOUD (:443)   •   1.31M ERCOT  |  49.7k forecasts (1.04M q)  |  7 SQL views  |  ASOF JOIN NASA",
        size=11,
        bold=True,
        color=C_OBSIDIAN,
    )

    _add_brutalist_card(s3, 0.55, 4.58, 8.90, 0.82, fill=C_WHITE, border=C_VERMILION, border_pt=1.4)
    _add_text(
        s3,
        0.72,
        4.78,
        8.55,
        0.45,
        "LANGFUSE CLOUD (OTel v4/v5)   •   4-Turn ReAct Trace ($0.00573)  |  3 Code Evals  |  8 Dataset Experiments  |  HITL",
        size=11,
        bold=True,
        color=C_VERMILION,
    )

    # Bottom 3 pillars
    pillars = [
        (0.55, "RULE 1 ENFORCED", "Mistral Large 4 chooses what to forecast via tool calls; zero LLM-invented forecast numbers."),
        (4.72, "ZERO LLM-AS-A-JUDGE", "Critic & evals are 100% deterministic code — catches green 200 OK failures automatically."),
        (8.88, "ROLL OUT ONLY AFTER HITL", "Human sign-off required in sandbox (Google SRE L2) with emergency Red Button pause."),
    ]
    for px, ptitle, pbody in pillars:
        _add_rect(s3, px, 5.72, 3.88, 1.15, fill=C_WHITE, border=C_CREAM_BORDER, border_pt=1.0)
        _add_rect(s3, px, 5.72, 3.88, 0.06, fill=C_ORANGE)
        _add_text(s3, px + 0.12, 5.84, 3.64, 0.28, ptitle, size=10, bold=True, color=C_VERMILION)
        _add_text(s3, px + 0.12, 6.12, 3.64, 0.70, pbody, size=10, color=C_OBSIDIAN)

    # ==========================================================================
    # SLIDE 4 — CLICKHOUSE AT SCALE & REAL TIMESTRAL-209M
    # ==========================================================================
    s4 = prs.slides.add_slide(blank)
    _add_chrome(s4, "ClickHouse at Scale & Real Timestral-209M Execution", 4)

    kpis = [
        ("ERCOT HISTORY", "1,310,435 rows"),
        ("FORECASTS STORED", "49,728+ rows"),
        ("QUANTILES STORED", "1.04M+ vals"),
        ("TIMESTRAL CPU", "53.3 ms / 48h"),
    ]
    for idx, (klabel, kval) in enumerate(kpis):
        kx = 0.55 + idx * 3.12
        _add_rect(s4, kx, 1.08, 2.90, 1.05, fill=C_WHITE, border=C_OBSIDIAN, border_pt=1.2)
        _add_rect(s4, kx, 2.08, 2.90, 0.08, fill=C_ORANGE)
        _add_text(s4, kx + 0.14, 1.18, 2.62, 0.28, klabel, size=9.5, bold=True, color=C_STEEL)
        _add_text(s4, kx + 0.14, 1.48, 2.62, 0.50, kval, size=20, bold=True, color=C_OBSIDIAN)

    _add_text(s4, 0.55, 2.45, 6.0, 0.35, "Strictly Causal SQL Heavy Lifting (HTTPS :443)", size=14, bold=True, color=C_OBSIDIAN)
    _add_bullets(
        s4,
        0.55,
        2.92,
        5.95,
        3.85,
        [
            ("11 series + joint 8-zone (131.9 ms):", "Joint (1,8,336) 8-zone stress pass; summing zonal q90 inflates width +18.4% → 4CP stays strictly univariate."),
            ("Zero future leakage:", "ercot_system_hourly sums complete 8-zone hours; ercot_hourly_as_of enforces strict 1h publication lag."),
            ("NASA POWER ASOF LEFT JOIN:", "9,720 real hourly satellite rows (DFW, Houston, Austin) joined natively in ClickHouse SQL."),
            ("Honest provenance & zero TimesFM leak:", "ClickHouse supplies history & persists 21q results; published backtest ran local_timestral_209m (53.3 ms CPU); SQL UDF aiForecast wired & rejects 9q TimesFM."),
            ("7 live SQL views + 2024 OOD:", "Includes v_ercot_cqr_vs_raw_sql, v_ercot_2024_ood_sql & 71,603 EIA-930 rows via url() (2021 untouched)."),
        ],
        size=11.5,
        space_after=8,
    )

    _add_brutalist_card(s4, 6.78, 2.45, 5.98, 4.30, fill=C_OBSIDIAN, border=C_ORANGE, shadow_color=C_ORANGE, border_pt=1.5)
    _add_text(s4, 6.98, 2.58, 5.58, 0.30, "CLICKHOUSE SQL (CAUSAL 8-ZONE AGGREGATE)", size=10, bold=True, color=C_YELLOW)
    sql_snippet = (
        "SELECT\n"
        "  timestamp,\n"
        "  sum(target) AS system_mw,\n"
        "  max(system_mw) OVER (\n"
        "    PARTITION BY toYYYYMM(timestamp)\n"
        "    ORDER BY timestamp\n"
        "    ROWS BETWEEN UNBOUNDED PRECEDING\n"
        "      AND CURRENT ROW\n"
        "  ) AS causal_running_max\n"
        "FROM ercot\n"
        "WHERE timestamp <= {as_of:DateTime}\n"
        "GROUP BY timestamp\n"
        "HAVING count() = 8;\n\n"
        "-- + 7 live SQL views (incl. CQR & 2024 OOD)\n"
        "-- + ASOF LEFT JOIN NASA POWER & 20 4CP peaks"
    )
    _add_text(s4, 6.98, 2.95, 5.58, 3.65, sql_snippet, size=10.5, color=C_CREAM, font=FONT_MONO)

    # ==========================================================================
    # SLIDE 5 — HELD-OUT 3-SUMMER SCOREBOARD (2018–2020)
    # ==========================================================================
    s5 = prs.slides.add_slide(blank)
    _add_chrome(s5, "3-Summer Replay Scoreboard (2018–2020; 2021 Untouched Holdout)", 5)

    # Left visual horizontal bar chart built with crisp native editable shapes!
    _add_brutalist_card(s5, 0.55, 1.08, 5.85, 5.65, fill=C_WHITE, border=C_OBSIDIAN)
    _add_text(s5, 0.75, 1.22, 5.45, 0.35, "Modeled 3-Summer Net Value (M$ USD)*", size=12.5, bold=True, color=C_OBSIDIAN)
    _add_text(s5, 0.75, 1.54, 5.45, 0.28, "Equal 18h/month cap · 366 daily origins · 17,568 matched hours", size=9.5, color=C_STEEL)

    zero_x = 2.65
    scale = 0.56  # inches per $1M
    _add_rect(s5, zero_x, 1.92, 0.02, 4.48, fill=C_OBSIDIAN)
    bars = [
        ("Timestral 2880h c*", 5.50, C_SAFE_EMERALD, "+$5.50M"),
        ("Online CQR 720h c*", 4.68, C_SAFE_EMERALD, "+$4.68M"),
        ("Raw 720h 21q c*", 4.14, C_SAFE_EMERALD, "+$4.14M"),
        ("Timestral q50", 2.90, C_ORANGE, "+$2.90M"),
        ("Fixed 16–19h", -0.02, C_CRIMSON, "-$0.02M"),
        ("Seasonal J−7", -0.42, C_CRIMSON, "-$0.42M"),
    ]
    for i, (blabel, val, bcol, vstr) in enumerate(bars):
        by = 2.05 + i * 0.72
        _add_text(s5, 0.68, by + 0.06, 1.88, 0.34, blabel, size=10, bold=(i == 0), color=C_OBSIDIAN, align=PP_ALIGN.RIGHT)
        bw = max(0.08, abs(val) * scale)
        bx = zero_x if val >= 0 else zero_x - bw
        _add_rect(s5, bx, by + 0.04, bw, 0.38, fill=bcol, border=C_OBSIDIAN, border_pt=0.9)
        lx = bx + bw + 0.08 if val >= 0 else zero_x + 0.10
        _add_text(s5, lx, by + 0.06, 1.10, 0.34, vstr, size=10, bold=True, color=C_OBSIDIAN if val >= 0 else C_CRIMSON)

    # Right editable table + bullets
    table_shape = s5.shapes.add_table(7, 5, Inches(6.65), Inches(1.08), Inches(6.12), Inches(3.15))
    tbl = table_shape.table
    col_ws = [2.22, 0.92, 0.80, 1.00, 1.18]
    for i, cw in enumerate(col_ws):
        tbl.columns[i].width = Inches(cw)

    headers = ["Policy (18h/mo cap)", "Hits", "Hours", "Cost*", "Net*"]
    rows_data = [
        ["Timestral 2880h c*", "10 / 12", "150 h", "$1.50M", "+$5.50M"],
        ["Online CQR 720h c*", "9 / 12", "162 h", "$1.62M", "+$4.68M"],
        ["Raw 720h 21q c*", "8 / 12", "146 h", "$1.46M", "+$4.14M"],
        ["Timestral q50 only", "5 / 12", "60 h", "$0.60M", "+$2.90M"],
        ["Fixed 16:00–19:00", "3 / 12", "212 h", "$2.12M", "-$0.02M"],
        ["Seasonal J−7", "0 / 12", "42 h", "$0.42M", "-$0.42M"],
    ]
    for c_idx, htext in enumerate(headers):
        cell = tbl.cell(0, c_idx)
        cell.fill.solid()
        cell.fill.fore_color.rgb = C_OBSIDIAN
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = cell.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.RIGHT
        r = p.add_run()
        r.text = htext
        r.font.name = FONT_SANS
        r.font.size = Pt(10)
        r.font.bold = True
        r.font.color.rgb = C_WHITE

    for r_idx, rvals in enumerate(rows_data, start=1):
        is_top = r_idx == 1
        for c_idx, val in enumerate(rvals):
            cell = tbl.cell(r_idx, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = C_SAFE_BG if is_top else C_WHITE
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.RIGHT
            r = p.add_run()
            r.text = val
            r.font.name = FONT_SANS
            r.font.size = Pt(10)
            r.font.bold = is_top or (c_idx == 4)
            if c_idx == 4 and val.startswith("-"):
                r.font.color.rgb = C_CRIMSON
            elif is_top:
                r.font.color.rgb = C_SAFE_EMERALD if c_idx == 4 else C_OBSIDIAN
            else:
                r.font.color.rgb = C_OBSIDIAN

    _add_bullets(
        s5,
        6.65,
        4.42,
        6.10,
        2.45,
        [
            ("4-Arm Native Ablation (70k hrs, zero ext. data):", "4-month 2,880h context hits 10/12 (+$5.50M, MAE 2,103 MW); 720h calendar known_cov hits 9/12 (+$4.82M)."),
            ("Pre-registered S2 study (2015–18 → 19–20):", "2880h + recal. cuts CRPS −5.2% (1,516 MW), lifts PM cov. 70.9% → 79.7%, only positive policy at $1,500/MWh."),
            ("*Editable hypotheses:", "40 MW flex, $70k/MW·yr, $250/MWh, 0.48 tCO₂/MWh (EPA eGRID ERCT). 2021 untouched for jury holdout."),
        ],
        size=10.3,
        space_after=5,
    )

    # ==========================================================================
    # SLIDE 6 — LIVE SLIDE-13 CASE & CRITIC VETO (2020-06-08)
    # ==========================================================================
    s6 = prs.slides.add_slide(blank)
    _add_chrome(s6, "Live Case (2020-06-08): Tail Quantiles Alert & Code Critic Blocks SLA", 6)

    _add_rect(s6, 0.55, 1.05, 12.23, 0.88, fill=C_OBSIDIAN, border=C_ORANGE, border_pt=1.4)
    _add_text(
        s6,
        0.75,
        1.14,
        11.85,
        0.72,
        "REAL SLIDE-13 CASE (AS_OF 2020-06-08 06:00 CT): Official 4CP hit 67,839 MW at 18:00 CT.\n"
        "Median q50 = 67,375 MW MISSED (HTTP 200 OK)   |   q90 = 70,806 MW (P = 46.2% ≥ 25%) CAUGHT CLEANLY inside unified [16:00–18:00 CT] window.",
        size=11.2,
        bold=True,
        color=C_WHITE,
    )

    # Left VETO card
    _add_brutalist_card(s6, 0.55, 2.22, 5.92, 4.15, fill=C_VETO_BG, border=C_CRIMSON, shadow_color=C_CRIMSON, border_pt=1.6)
    _add_text(s6, 0.78, 2.38, 5.45, 0.36, "DRAFT #1 — VETO (constraints_pass = 0)", size=13.5, bold=True, color=C_CRIMSON)
    _add_bullets(
        s6,
        0.78,
        2.85,
        5.45,
        3.35,
        [
            ("Proposed:", "Shed full 50.0 MW across all 4 sandbox GPU jobs."),
            ("Blocked — prod-inference-tier0 (15 MW):", "Flex 0 strict real-time inference SLA — NEVER shed."),
            ("Blocked — pretrain-uncheckpointed (10 MW):", "Checkpoint age 47 min > 20 min safety limit."),
            ("Outcome:", "Execution HALTED deterministically in Python → triggers multi-turn Mistral Large 4 revision."),
        ],
        size=11.5,
        bullet_color=C_CRIMSON,
        space_after=8,
    )

    # Right GO card
    _add_brutalist_card(s6, 6.85, 2.22, 5.92, 4.15, fill=C_SAFE_BG, border=C_SAFE_EMERALD, shadow_color=C_SAFE_EMERALD, border_pt=1.6)
    _add_text(s6, 7.08, 2.38, 5.45, 0.36, "DRAFT #2 — GO (constraints_pass = 1)", size=13.5, bold=True, color=C_SAFE_EMERALD)
    _add_bullets(
        s6,
        7.08,
        2.85,
        5.45,
        3.35,
        [
            ("Revised Safe Plan:", "Shed 25.0 MW of verified Flex 2–3 batch jobs only:"),
            ("train-llm-v4-batch (18 MW, ckpt 8m):", "Fresh checkpoint — safe pause & resume."),
            ("eval-sweep-overnight (7 MW, ckpt 12m):", "Deferrable sweep — zero customer SLA impact."),
            ("Explicit Math:", "$12.5k shed cost vs $437.5k cond. benefit (2.9% ratio; 24.0 tCO₂ peaker avoided*)."),
            ("HITL Sandbox:", "APPROVE 25 MW locked unless Critic = GO (+ RED BUTTON)."),
        ],
        size=11.2,
        bullet_color=C_SAFE_EMERALD,
        space_after=6,
    )

    _add_text(
        s6,
        0.55,
        6.55,
        12.23,
        0.35,
        "Synthetic Sandbox GPU Registry explicitly tagged is_synthetic=True (Rule 5 & Rule 6 disclosure).",
        size=10,
        italic=True,
        color=C_STEEL,
        align=PP_ALIGN.CENTER,
    )

    # ==========================================================================
    # SLIDE 7 — OBSERVABILITY & DETERMINISTIC EVALS IN LANGFUSE
    # ==========================================================================
    s7 = prs.slides.add_slide(blank)
    _add_chrome(s7, "Observability & Deterministic Evals in Langfuse (Zero LLM-Judge)", 7)

    _add_text(s7, 0.55, 1.12, 6.4, 0.38, "Every Agent Run Audited End-to-End (OTel v4/v5)", size=14.5, bold=True, color=C_OBSIDIAN)
    _add_bullets(
        s7,
        0.55,
        1.62,
        6.35,
        5.10,
        [
            ("Cross-linked trace:", "langfuse_trace_id persisted inside ClickHouse forecasts and agent_outputs rows."),
            ("Full span tree:", "4-turn ReAct Mistral Large 4 (5 tools) → ClickHouse SQL → Timestral-209M 21q → Code Critic VETO → Revision → Ministral-14B numeric guard → HITL."),
            ("Exact cost & latency per run:", "Live 4-turn ReAct trace $0.00573/run (Timestral-209M local CPU = $0.00)."),
            ("8 Langfuse Dataset Experiments:", "All 8 policies (incl. 2,880h 10/12 +$5.50M) scored by independent Hour-Ending code evaluators."),
            ("Human ANNOTATION score:", "Pushed live to Langfuse when the operator clicks Approve / Reduce / Reject."),
        ],
        size=12,
        space_after=10,
    )

    _add_brutalist_card(s7, 7.20, 1.12, 5.55, 3.65, fill=C_WHITE, border=C_OBSIDIAN)
    _add_text(s7, 7.42, 1.28, 5.10, 0.32, "3 DETERMINISTIC CODE EVALUATORS", size=11.5, bold=True, color=C_VERMILION)
    _add_bullets(
        s7,
        7.42,
        1.68,
        5.10,
        2.95,
        [
            ("1. missed_4cp_green_trace (Slide 13):", "Scores 0 whenever HTTP 200 q50 misses a tail peak caught by q90 / c*."),
            ("2. constraints_pass_initial / final (Slide 17):", "Scores 0 on Draft #1 VETO, 1 after verified safe revision."),
            ("3. run_cost_usd & expected_net_value:", "Exact USD inference cost vs modeled net savings."),
        ],
        size=11.2,
        space_after=10,
    )

    _add_brutalist_card(s7, 7.20, 5.05, 5.55, 1.72, fill=C_OBSIDIAN, border=C_YELLOW, shadow_color=C_ORANGE, border_pt=1.4)
    _add_text(s7, 7.42, 5.18, 5.10, 0.30, "VERIFIED LIVE PUBLIC LANGFUSE LINKS", size=10.5, bold=True, color=C_YELLOW)
    _add_text(
        s7,
        7.42,
        5.55,
        5.10,
        1.10,
        "Live 4-Turn ReAct Trace ($0.00573):\ncloud.langfuse.com/.../traces/0d7c855443a7c961b10b0cacf20b793b\n\n8-Policy Experiments (2880h 10/12):\ncloud.langfuse.com/.../experiments/results?baseline=b419b8561df750b5",
        size=9.2,
        color=C_CREAM,
        font=FONT_MONO,
    )

    # ==========================================================================
    # SLIDE 8 — HONEST MISSES, CALIBRATION & PUCT PROJECT 58000
    # ==========================================================================
    s8 = prs.slides.add_slide(blank)
    _add_chrome(s8, "Honest Misses, Calibration Audit & Regulatory Resilience", 8)

    _add_text(s8, 0.55, 1.10, 6.2, 0.36, "Measured Calibration & Real Misses", size=14.5, bold=True, color=C_CRIMSON)
    _add_bullets(
        s8,
        0.55,
        1.58,
        6.25,
        5.25,
        [
            ("Calibration fix (Online CQR):", f"Raw q10–q90 = {float(cal.get('coverage_q10_q90', 0.7428))*100:.1f}% → causal 30d Online CQR lifts to 78.9% (+4.66 pp), q05–q95: 85.4% → 88.3%; MAE = {cal.get('mae_q50_mw', 2204.1):,.0f} MW."),
            ("2024 OOD (85.6 GW, strict 1h pub lag):", "Zero-shot CQR hits 80.29% / 90.09% (4,480 hrs) & 3/3 PUCT 55999 peaks inside q10–q90 — yet 0/3 load-only alerts crossed c*=25% (P ≤ 13%)."),
            ("NASA POWER ASOF JOIN Weather Proof:", "9,720 satellite rows (20 Summer 2020 origins): 100%-causal past_nasa cuts 48h MAE −23.4% (Sep 1 −34%); noisy HRRR proxy −31.3% (Sep 1 −54%)!"),
            ("Timing & event traps:", "2019-07-30 heatwave (P=1.0%); 2020-09-01 14:30 CT; 2024-06-30 Sunday 17:45 CT (33rd real-time)."),
            ("Data caveats:", "Hourly vs 15-min settlement (9/12 top hour); Feb 2021 Uri censorship; ERA5 reanalysis excluded from future covariates."),
        ],
        size=11.2,
        bullet_color=C_CRIMSON,
        space_after=8,
    )

    _add_brutalist_card(s8, 7.10, 1.15, 5.65, 5.55, fill=C_AMBER_BG, border=C_OBSIDIAN, shadow_color=C_ORANGE, border_pt=1.4)
    _add_text(s8, 7.35, 1.32, 5.15, 0.35, "REGULATORY RESILIENCE: PUCT PROJECT 58000", size=11.5, bold=True, color=C_VERMILION)
    _add_text(
        s8,
        7.35,
        1.78,
        5.15,
        1.75,
        "Texas SB 6 / PUCT Project 58000 proposes shifting ERCOT from 4CP (15-min) to 12CP (30-min) with a minimum billable demand for large loads (no adoption order confirmed as of Dec 5, 2026).",
        size=11.5,
        color=C_OBSIDIAN,
    )
    _add_text(s8, 7.35, 3.45, 5.15, 0.32, "OUR ENGINEERING ANSWER", size=11, bold=True, color=C_OBSIDIAN)
    _add_bullets(
        s8,
        7.35,
        3.82,
        5.15,
        2.65,
        [
            ("Parametric regime toggle:", "EconomicConfig.peaks_per_year switches 4CP ↔ 12CP in one UI/API parameter."),
            ("Contract honesty:", "If a minimum billable demand dominates a site's tariff, shaving peaks barely changes the bill — full contract validation is required before deployment."),
            ("Next step for production:", "Validate actual meter drop + 15-min telemetry on a real site contract."),
        ],
        size=11,
        space_after=7,
    )

    # ==========================================================================
    # SLIDE 9 — 3-MINUTE LIVE DEMO BLUEPRINT & HOLDOUT CLI
    # ==========================================================================
    s9 = prs.slides.add_slide(blank)
    _add_chrome(s9, "3-Minute Live Demo Blueprint (5 Beats) & Judge Holdout Ready", 9)

    beats = [
        ("01 · TRIGGER", "0:00 – 0:20", "Operator asks about remaining monthly curtailment budget at AS_OF."),
        ("02 · PLAN", "0:20 – 0:40", "Mistral Large 4 plans & invokes Data + Forecast tool calls."),
        ("03 · SQL + 2880H", "0:40 – 1:20", "ClickHouse SQL + 2880h 10/12 (+$5.50M) + 8-zone Texas stress UI."),
        ("04 · VETO + HITL", "1:20 – 2:20", "Flex 0 VETO (=0) → Safe 25 MW (=1) → Optimistral Web UI + Red Button."),
        ("05 · LANGFUSE", "2:20 – 3:00", "4-turn ReAct trace ($0.00573), 8 Experiments & honest misses."),
    ]
    for i, (btitle, btime, bdesc) in enumerate(beats):
        bx = 0.55 + i * 2.50
        _add_brutalist_card(s9, bx, 1.25, 2.26, 2.25, fill=C_WHITE, border=C_OBSIDIAN)
        _add_rect(s9, bx, 1.25, 2.26, 0.08, fill=C_VERMILION)
        _add_text(s9, bx + 0.10, 1.40, 2.06, 0.30, btitle, size=11, bold=True, color=C_VERMILION)
        _add_text(s9, bx + 0.10, 1.72, 2.06, 0.28, btime, size=9.5, bold=True, color=C_STEEL)
        _add_text(s9, bx + 0.10, 2.05, 2.06, 1.35, bdesc, size=10.5, color=C_OBSIDIAN)
        if i < 4:
            _add_text(s9, bx + 2.28, 2.12, 0.22, 0.35, "→", size=14, bold=True, color=C_VERMILION, align=PP_ALIGN.CENTER)

    _add_brutalist_card(s9, 0.55, 4.00, 12.23, 1.40, fill=C_OBSIDIAN, border=C_ORANGE, shadow_color=C_ORANGE, border_pt=1.4)
    _add_text(s9, 0.78, 4.14, 11.8, 0.30, "# JUDGE HIDDEN HOLDOUT CLI (2021 UNTOUCHED — RUNS END-TO-END IN < 3 MIN):", size=10, bold=True, color=C_YELLOW, font=FONT_MONO)
    _add_text(
        s9,
        0.78,
        4.52,
        11.8,
        0.65,
        'python -m src.run_holdout --as-of "2021-07-15T06:00:00" --horizon 48 --window-hours 2 --series ERCOT_SYSTEM',
        size=12,
        bold=True,
        color=C_WHITE,
        font=FONT_MONO,
    )

    _add_rect(s9, 0.55, 5.78, 5.95, 1.00, fill=C_WHITE, border=C_OBSIDIAN)
    _add_text(s9, 0.72, 5.88, 5.6, 0.28, "GITHUB REPOSITORY", size=9.5, bold=True, color=C_VERMILION)
    _add_text(s9, 0.72, 6.18, 5.6, 0.45, "github.com/medhiblk/Mistral-x-Clickhouse-Ahead-of-Time-Hackathon", size=10.5, color=C_OBSIDIAN, font=FONT_MONO)

    _add_rect(s9, 6.83, 5.78, 5.95, 1.00, fill=C_WHITE, border=C_OBSIDIAN)
    _add_text(s9, 7.00, 5.88, 5.6, 0.28, "LANGFUSE PUBLIC TRACE & EXPERIMENTS", size=9.5, bold=True, color=C_VERMILION)
    _add_text(s9, 7.00, 6.18, 5.6, 0.45, "cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/traces/1509b9d4e6bc10a629200e78f3da6134", size=9.2, color=C_OBSIDIAN, font=FONT_MONO)

    SLIDES_DIR.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUT_PPTX))
    cropped_fissure.unlink(missing_ok=True)
    print(f"Built editable 9-slide PPTX: {OUT_PPTX} ({OUT_PPTX.stat().st_size / 1024:.1f} KiB)")
    return OUT_PPTX


if __name__ == "__main__":
    build()
