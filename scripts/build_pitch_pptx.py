#!/usr/bin/env python3
"""Build a simplified, ultra-visual, low-text 6-slide stage pitch deck (`slides/coupe_les_gpu_pitch.pptx`)
for COUPE LES GPU by Optimistral (Mistral AI x ClickHouse x Langfuse Hackathon).

Matches `slides/coupe_les_gpu_pitch.tex` in the Mistral x Optimus Prime stage palette
(#FFFAEB warm paper, #0B1018 obsidian, #1D4ED8 Prime blue, 5-band Mistral flame,
#DC1414 VETO crimson, #007A52 GO emerald).
"""

from __future__ import annotations

import io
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
DOCS_DIR = REPO_ROOT / "docs"
FIGURES_DIR = REPO_ROOT / "outputs" / "forecasting" / "figures"
OUT_PPTX = SLIDES_DIR / "coupe_les_gpu_pitch.pptx"

# --- Mistral x Optimus Prime Stage Palette ---
C_OBSIDIAN = RGBColor(0x0B, 0x10, 0x18)
C_CHARCOAL = RGBColor(0x16, 0x1D, 0x29)
C_STEEL = RGBColor(0x52, 0x52, 0x5B)
C_PAPER = RGBColor(0xFF, 0xFA, 0xEB)
C_PAPER_BORDER = RGBColor(0xD6, 0xCE, 0xB8)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_PRIME_BLUE = RGBColor(0x1D, 0x4E, 0xD8)
C_PRIME_BG = RGBColor(0xEF, 0xF6, 0xFF)
C_YELLOW = RGBColor(0xFF, 0xD8, 0x00)
C_GOLD = RGBColor(0xFF, 0xAF, 0x00)
C_ORANGE = RGBColor(0xFF, 0x82, 0x05)
C_VERMILION = RGBColor(0xFA, 0x50, 0x0F)
C_CRIMSON = RGBColor(0xE1, 0x05, 0x00)
C_VETO = RGBColor(0xDC, 0x14, 0x14)
C_VETO_BG = RGBColor(0xFE, 0xF2, 0xF2)
C_GO = RGBColor(0x00, 0x7A, 0x52)
C_GO_BG = RGBColor(0xEC, 0xFD, 0xF5)
C_AMBER_BG = RGBColor(0xFF, 0xF7, 0xED)

FONT_SANS = "Avenir Next"
FONT_MONO = "Menlo"
SLIDE_W = 13.333
SLIDE_H = 7.5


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


def _add_shadow_box(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: RGBColor,
    border: RGBColor = C_OBSIDIAN,
    border_pt: float = 1.25,
    offset: float = 0.055,
) -> Any:
    _add_rect(slide, x + offset, y + offset, w, h, fill=C_OBSIDIAN, border=None)
    return _add_rect(slide, x, y, w, h, fill=fill, border=border, border_pt=border_pt)


def _add_text(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    size: float = 14,
    bold: bool = False,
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
    run.font.color.rgb = color
    return tb


def _add_rich_runs(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    paragraphs: list[list[tuple[str, float, bool, RGBColor, str]]],
    align: PP_ALIGN = PP_ALIGN.LEFT,
    valign: MSO_ANCHOR = MSO_ANCHOR.TOP,
    space_after: float = 4.0,
) -> Any:
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = valign
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    for idx, runs in enumerate(paragraphs):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space_after if idx < len(paragraphs) - 1 else 0)
        for txt, sz, bld, col, fnt in runs:
            r = p.add_run()
            r.text = txt
            r.font.name = fnt
            r.font.size = Pt(sz)
            r.font.bold = bld
            r.font.color.rgb = col
    return tb


def _add_mistral_topbar(slide: Any) -> None:
    colors = [C_YELLOW, C_GOLD, C_ORANGE, C_VERMILION, C_CRIMSON]
    band_w = SLIDE_W / 5.0
    for i, col in enumerate(colors):
        _add_rect(slide, i * band_w, 0.0, band_w + 0.01, 0.09, fill=col, border=None)


def _add_header(slide: Any, title: str, tag_color: RGBColor, page_num: str) -> None:
    _set_bg(slide, C_PAPER)
    _add_mistral_topbar(slide)
    _add_text(slide, 0.45, 0.22, 8.8, 0.48, title, size=22, bold=True, color=C_OBSIDIAN)
    # Right tag + slide number
    _add_rect(slide, 9.65, 0.28, 2.55, 0.32, fill=tag_color, border=None)
    _add_text(
        slide, 9.65, 0.28, 2.55, 0.32, "COUPE LES GPU · OPTIMISTRAL",
        size=9.5, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
    )
    _add_rect(slide, 12.30, 0.28, 0.58, 0.32, fill=C_OBSIDIAN, border=None)
    _add_text(
        slide, 12.30, 0.28, 0.58, 0.32, page_num,
        size=9.5, bold=True, color=C_YELLOW, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
    )
    _add_rect(slide, 0.45, 0.74, SLIDE_W - 0.90, 0.02, fill=C_OBSIDIAN, border=None)


def _add_framed_image(
    slide: Any,
    img_path: Path,
    x: float,
    y: float,
    max_w: float,
    max_h: float,
    crop_box: tuple[int, int, int, int] | None = None,
    center_x: bool = True,
    pad: float = 0.0,
) -> tuple[float, float, float, float]:
    """Embed an image (optionally cropped in-memory via PIL) with aspect ratio preserved,
    crisp obsidian border, and brutalist offset shadow. Returns (left, top, width, height)."""
    with Image.open(img_path) as im:
        if crop_box is not None:
            im = im.crop(crop_box)
        iw, ih = im.size
        buf = io.BytesIO()
        fmt = "PNG" if img_path.suffix.lower() == ".png" else "JPEG"
        save_kwargs = {"quality": 95} if fmt == "JPEG" else {"optimize": True}
        im.save(buf, format=fmt, **save_kwargs)
        buf.seek(0)

    avail_w = max_w - 2 * pad
    avail_h = max_h - 2 * pad
    scale = min(avail_w / iw, avail_h / ih)
    pic_w = iw * scale
    pic_h = ih * scale
    box_w = pic_w + 2 * pad
    box_h = pic_h + 2 * pad
    box_x = x + (max_w - box_w) / 2.0 if center_x else x
    box_y = y

    _add_shadow_box(slide, box_x, box_y, box_w, box_h, fill=C_WHITE, border=C_OBSIDIAN, border_pt=1.3)
    slide.shapes.add_picture(
        buf,
        Inches(box_x + pad),
        Inches(box_y + pad),
        width=Inches(pic_w),
        height=Inches(pic_h),
    )
    return box_x, box_y, box_w, box_h


def build_deck() -> Path:
    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)
    blank = prs.slide_layouts[6]

    # =========================================================================
    # SLIDE 1 — COVER (FULL-BLEED HERO ARTWORK)
    # =========================================================================
    s1 = prs.slides.add_slide(blank)
    _set_bg(s1, C_OBSIDIAN)
    s1.shapes.add_picture(
        str(ASSETS_DIR / "hero_optimus_mistral.jpg"),
        Inches(0), Inches(0), width=Inches(SLIDE_W), height=Inches(SLIDE_H),
    )
    _add_mistral_topbar(s1)

    # Eyebrow badge
    _add_rect(s1, 0.62, 1.02, 4.35, 0.36, fill=C_PRIME_BLUE, border=None)
    _add_text(
        s1, 0.62, 1.02, 4.35, 0.36, "MISTRAL AI × CLICKHOUSE × LANGFUSE",
        size=10.5, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
    )

    # Giant Title + Subtitle
    _add_text(s1, 0.58, 1.56, 7.6, 0.95, "COUPE LES GPU", size=48, bold=True, color=C_WHITE)
    _add_text(s1, 0.60, 2.48, 5.0, 0.48, "by Optimistral", size=22, bold=True, color=C_YELLOW)

    # Crisp 2-line punchline
    _add_rich_runs(
        s1, 0.60, 3.16, 7.4, 1.15,
        [
            [
                ("Forecast Texas 4CP peaks with ", 16.5, False, C_PAPER, FONT_SANS),
                ("Timestral-209M.", 16.5, True, C_WHITE, FONT_SANS),
            ],
            [
                ("Prescribe safe GPU shedding with ", 16.5, False, C_PAPER, FONT_SANS),
                ("Mistral Large 4.", 16.5, True, C_WHITE, FONT_SANS),
            ],
        ],
        space_after=6,
    )

    # 3 Crisp KPI Badges
    _add_rect(s1, 0.62, 4.62, 3.05, 0.52, fill=C_CHARCOAL, border=C_GO, border_pt=1.6)
    _add_rich_runs(
        s1, 0.68, 4.62, 2.93, 0.52,
        [[
            ("10/12 peaks", 13, True, C_YELLOW, FONT_SANS),
            (" · +$5.50M", 13, True, C_WHITE, FONT_SANS),
        ]],
        align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
    )

    _add_rect(s1, 3.85, 4.62, 3.45, 0.52, fill=C_CHARCOAL, border=C_PRIME_BLUE, border_pt=1.6)
    _add_text(
        s1, 3.85, 4.62, 3.45, 0.52, "1.43M ClickHouse quantiles",
        size=13, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
    )

    _add_rect(s1, 0.62, 5.32, 4.15, 0.52, fill=C_CHARCOAL, border=C_ORANGE, border_pt=1.6)
    _add_text(
        s1, 0.62, 5.32, 4.15, 0.52, "Mistral Large 4 + Timestral-209M",
        size=13, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
    )

    # Team footer
    _add_rich_runs(
        s1, 0.62, 6.62, 7.5, 0.42,
        [[
            ("Team", 13, True, C_PAPER, FONT_SANS),
            ("  |  Medhi · SpaceSpectre · John · Duflosth", 13, False, C_PAPER_BORDER, FONT_SANS),
        ]],
    )

    # =========================================================================
    # SLIDE 2 — LE PROBLÈME (SLIDE 13)
    # =========================================================================
    s2 = prs.slides.add_slide(blank)
    _add_header(s2, "Le Problème · 1 pic 4CP = $700k", C_VETO, "2 / 6")

    # Top hero visual (grid_fissure_gpu.jpg)
    _add_framed_image(
        s2, ASSETS_DIR / "grid_fissure_gpu.jpg",
        x=0.45, y=0.92, max_w=SLIDE_W - 0.90, max_h=3.68, center_x=True,
    )

    # 3 Big Punchy Cards
    card_w = 3.96
    card_h = 2.15
    card_y = 4.92
    gap = 0.275
    cards_s2 = [
        (
            C_VETO_BG, C_VETO, "$700k", C_VETO, 32,
            [
                [
                    ("en jeu sur ", 14.5, False, C_OBSIDIAN, FONT_SANS),
                    ("1 seul pic 4CP", 14.5, True, C_OBSIDIAN, FONT_SANS),
                    (" de 15 min", 14.5, False, C_OBSIDIAN, FONT_SANS),
                ],
                [("(40 MW = 28k GPUs)", 12.5, False, C_STEEL, FONT_SANS)],
            ],
        ),
        (
            C_AMBER_BG, C_ORANGE, "q50 reste « vert »", C_OBSIDIAN, 22,
            [
                [
                    ("et rate plus de la moitié des pics ", 14.5, False, C_OBSIDIAN, FONT_SANS),
                    ("(5/12)", 14.5, True, C_OBSIDIAN, FONT_SANS),
                ],
            ],
        ),
        (
            C_GO_BG, C_GO, "Notre règle", C_GO, 22,
            [
                [
                    ("21 quantiles Timestral → couper si ", 13.8, False, C_OBSIDIAN, FONT_SANS),
                    ("P(pic) > c*", 13.8, True, C_OBSIDIAN, FONT_MONO),
                    (" + ", 13.8, False, C_OBSIDIAN, FONT_SANS),
                    ("Critic VETO 100 % code", 13.8, True, C_OBSIDIAN, FONT_SANS),
                ],
            ],
        ),
    ]
    for i, (bg, bar, headline, hcol, hsz, body_runs) in enumerate(cards_s2):
        cx = 0.45 + i * (card_w + gap)
        _add_shadow_box(s2, cx, card_y, card_w, card_h, fill=bg, border=C_OBSIDIAN, border_pt=1.2)
        _add_rect(s2, cx, card_y, card_w, 0.10, fill=bar, border=None)
        _add_text(s2, cx + 0.16, card_y + 0.22, card_w - 0.32, 0.62, headline, size=hsz, bold=True, color=hcol)
        _add_rich_runs(s2, cx + 0.16, card_y + 0.94, card_w - 0.32, 1.08, body_runs, space_after=4)

    # =========================================================================
    # SLIDE 3 — DÉMO LIVE (COCKPIT 3 MIN)
    # =========================================================================
    s3 = prs.slides.add_slide(blank)
    _add_header(s3, "Démo Live · Cockpit Opérateur (3 min)", C_PRIME_BLUE, "3 / 6")

    # Giant full-width cockpit screenshot (~78% of visual canvas!)
    _add_framed_image(
        s3, ASSETS_DIR / "screen_demo_cockpit.png",
        x=0.45, y=0.88, max_w=SLIDE_W - 0.90, max_h=5.62, center_x=True,
    )

    # 3 Ultra-short bottom pills
    pills_s3 = [
        (0.45, 4.15, C_PRIME_BLUE, C_WHITE, "Timestral-209M 21q + Texas 8-Zones (132 ms)"),
        (4.78, 4.72, C_ORANGE, C_OBSIDIAN, "Mistral Large 4 ReAct + Critic VETO 100% Python"),
        (9.68, 3.20, C_GO, C_WHITE, "Sandbox HITL + Red Button"),
    ]
    for px, pw, bg, fg, label in pills_s3:
        _add_rect(s3, px, 6.68, pw, 0.56, fill=bg, border=C_OBSIDIAN, border_pt=1.0)
        _add_text(
            s3, px + 0.04, 6.68, pw - 0.08, 0.56, label,
            size=11.5, bold=True, color=fg, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
        )

    # =========================================================================
    # SLIDE 4 — INCERTITUDE & SÉCURITÉ OPÉRATEUR
    # =========================================================================
    s4 = prs.slides.add_slide(blank)
    _add_header(s4, "Incertitude & Sécurité Opérateur", C_PRIME_BLUE, "4 / 6")

    # Left: Hero Armor Plate + HITL Sign-Off (cropped cleanly via PIL)
    _add_rect(s4, 0.45, 0.96, 3.45, 0.34, fill=C_PRIME_BLUE, border=None)
    _add_text(
        s4, 0.45, 0.96, 3.45, 0.34, "PRESCRIPTION · P(PIC) VS c* + HITL",
        size=10.5, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
    )
    _add_framed_image(
        s4, DOCS_DIR / "optimistral_dashboard.png",
        x=0.45, y=1.38, max_w=6.05, max_h=4.35,
        crop_box=(50, 260, 2085, 1470), center_x=False,
    )

    # Right: 21q Fan + Texas 8-Zones (cropped cleanly via PIL)
    _add_rect(s4, 6.72, 0.96, 3.65, 0.34, fill=C_ORANGE, border=None)
    _add_text(
        s4, 6.72, 0.96, 3.65, 0.34, "TIMESTRAL-209M 21Q + TEXAS 8-ZONES",
        size=10.5, bold=True, color=C_OBSIDIAN, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
    )
    _add_framed_image(
        s4, ASSETS_DIR / "screen_fan_texas.png",
        x=6.72, y=1.38, max_w=6.16, max_h=4.35,
        crop_box=(30, 335, 2085, 1506), center_x=False,
    )

    # Bottom Punchy Caption Banner
    _add_rect(s4, 0.45, 6.08, SLIDE_W - 0.90, 0.98, fill=C_OBSIDIAN, border=None)
    _add_rect(s4, 0.45, 6.08, 0.11, 0.98, fill=C_PRIME_BLUE, border=None)
    _add_rect(s4, SLIDE_W - 0.56, 6.08, 0.11, 0.98, fill=C_GO, border=None)
    _add_rich_runs(
        s4, 0.72, 6.08, SLIDE_W - 1.44, 0.98,
        [[
            ("« De la prévision probabiliste (", 15.5, False, C_PAPER, FONT_SANS),
            ("q10–q90", 15.5, True, C_YELLOW, FONT_MONO),
            (") à la prescription signée par l'opérateur — ", 15.5, False, C_PAPER, FONT_SANS),
            ("zéro SLA touché", 15.5, True, C_YELLOW, FONT_SANS),
            (". »", 15.5, False, C_PAPER, FONT_SANS),
        ]],
        align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE,
    )

    # =========================================================================
    # SLIDE 5 — RÉSULTATS PROUVÉS (ZÉRO TRUCAGE)
    # =========================================================================
    s5 = prs.slides.add_slide(blank)
    _add_header(s5, "Résultats Prouvés · Zéro Trucage", C_GO, "5 / 6")

    # Left measured chart (Equal-spend curve, 1.5 ratio -> 6.38 x 4.25 in)
    _add_framed_image(
        s5, FIGURES_DIR / "equal_spend_test_ref_vs_new.png",
        x=0.85, y=0.92, max_w=6.60, max_h=4.35, center_x=False, pad=0.06,
    )
    # Right measured chart (Reliability curve, 1.0 ratio -> 4.35 x 4.35 in)
    _add_framed_image(
        s5, FIGURES_DIR / "reliability_test_before_after.png",
        x=8.10, y=0.92, max_w=4.40, max_h=4.35, center_x=False, pad=0.06,
    )

    # 3 Big KPI Pills at bottom
    kpis_s5 = [
        (C_GO_BG, C_GO, "10 / 12 (83,3 %) · +$5,50M", C_GO, "contexte 2 880 h · 2 880 tCO₂*"),
        (C_PRIME_BG, C_PRIME_BLUE, "80,3 % / 90,1 % OOD 2024", C_PRIME_BLUE, "85,6 GW · lag 1h strict"),
        (C_AMBER_BG, C_ORANGE, "−23,4 % / −31,3 % MAE", C_OBSIDIAN, "NASA POWER ASOF JOIN"),
    ]
    for i, (bg, stripe, big, bcol, sub) in enumerate(kpis_s5):
        kx = 0.45 + i * (card_w + gap)
        _add_shadow_box(s5, kx, 5.62, card_w, 1.38, fill=bg, border=C_OBSIDIAN, border_pt=1.2)
        _add_rect(s5, kx, 5.62, 0.11, 1.38, fill=stripe, border=None)
        _add_text(s5, kx + 0.24, 5.82, card_w - 0.34, 0.48, big, size=15.5, bold=True, color=bcol)
        _add_text(s5, kx + 0.24, 6.38, card_w - 0.34, 0.42, sub, size=13, bold=False, color=C_OBSIDIAN)

    # =========================================================================
    # SLIDE 6 — PREUVE STACK, HONNÊTETÉ & QUESTIONS
    # =========================================================================
    s6 = prs.slides.add_slide(blank)
    _add_header(s6, "Preuve Stack, Honnêteté & Questions", C_VERMILION, "6 / 6")

    stack_cards = [
        (
            "CLICKHOUSE CLOUD", C_PRIME_BLUE, C_WHITE,
            "1,43M+", C_PRIME_BLUE, "quantiles persistés",
            [
                [("■  ", 12, True, C_PRIME_BLUE, FONT_SANS), ("12 séries · 7 vues SQL", 15, False, C_OBSIDIAN, FONT_SANS)],
                [("■  ", 12, True, C_PRIME_BLUE, FONT_SANS), ("Pont ", 15, False, C_OBSIDIAN, FONT_SANS), ("/api/timestral-udf", 14, True, C_OBSIDIAN, FONT_MONO)],
            ],
        ),
        (
            "LANGFUSE CLOUD", C_ORANGE, C_OBSIDIAN,
            "8", C_VERMILION, "Experiments côte à côte",
            [
                [("■  ", 12, True, C_ORANGE, FONT_SANS), ("Trace ", 15, False, C_OBSIDIAN, FONT_SANS), ("HTTP 200", 14, True, C_OBSIDIAN, FONT_MONO), (" ($0,0057/run)", 14.5, False, C_OBSIDIAN, FONT_SANS)],
                [("■  ", 12, True, C_ORANGE, FONT_SANS), ("Zéro LLM-as-a-judge", 15, False, C_OBSIDIAN, FONT_SANS)],
            ],
        ),
        (
            "TRANSPARENCE", C_VETO, C_WHITE,
            "2021", C_GO, "100 % vierge (holdout)",
            [
                [("■  ", 12, True, C_VETO, FONT_SANS), ("Miss : 1er sept. 14h30 CT", 15, False, C_OBSIDIAN, FONT_SANS)],
                [("■  ", 12, True, C_VETO, FONT_SANS), ("0/3", 14.5, True, C_OBSIDIAN, FONT_MONO), (" OOD 2024 sans météo", 15, False, C_OBSIDIAN, FONT_SANS)],
            ],
        ),
    ]
    for i, (hdr, hbg, hfg, stat, scol, slabel, bullets) in enumerate(stack_cards):
        sx = 0.45 + i * (card_w + gap)
        _add_shadow_box(s6, sx, 1.05, card_w, 4.48, fill=C_WHITE, border=C_OBSIDIAN, border_pt=1.25)
        _add_rect(s6, sx, 1.05, card_w, 0.68, fill=hbg, border=None)
        _add_text(
            s6, sx + 0.18, 1.05, card_w - 0.36, 0.68, hdr,
            size=16, bold=True, color=hfg, valign=MSO_ANCHOR.MIDDLE,
        )
        _add_text(s6, sx + 0.18, 1.92, card_w - 0.36, 0.92, stat, size=44, bold=True, color=scol)
        _add_text(s6, sx + 0.18, 2.84, card_w - 0.36, 0.42, slabel, size=15, bold=True, color=C_STEEL)
        _add_rich_runs(s6, sx + 0.18, 3.55, card_w - 0.36, 1.72, bullets, space_after=10)

    # Bottom Obsidian Finale Banner + 5-band Mistral flame strip
    _add_rect(s6, 0.45, 5.88, SLIDE_W - 0.90, 1.18, fill=C_OBSIDIAN, border=None)
    flame = [C_YELLOW, C_GOLD, C_ORANGE, C_VERMILION, C_CRIMSON]
    fw = (SLIDE_W - 0.90) / 5.0
    for i, col in enumerate(flame):
        _add_rect(s6, 0.45 + i * fw, 6.98, fw + 0.01, 0.08, fill=col, border=None)

    _add_text(
        s6, 0.78, 5.96, 6.8, 0.94, "« Roll out — Questions ? »",
        size=30, bold=True, color=C_YELLOW, valign=MSO_ANCHOR.MIDDLE,
    )
    _add_rich_runs(
        s6, 7.60, 6.02, 4.95, 0.86,
        [
            [("COUPE LES GPU · by Optimistral", 14.5, True, C_PAPER, FONT_SANS)],
            [("Medhi · SpaceSpectre · John · Duflosth", 12, False, C_PAPER_BORDER, FONT_SANS)],
        ],
        align=PP_ALIGN.RIGHT, valign=MSO_ANCHOR.MIDDLE, space_after=3,
    )

    OUT_PPTX.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUT_PPTX))
    print(f"Wrote {OUT_PPTX} ({OUT_PPTX.stat().st_size / 1024:.1f} KB, {len(prs.slides)} slides)")
    return OUT_PPTX


if __name__ == "__main__":
    build_deck()
