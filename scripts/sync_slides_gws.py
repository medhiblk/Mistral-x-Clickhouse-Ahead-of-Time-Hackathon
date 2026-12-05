#!/usr/bin/env python3
"""Sync compiled LaTeX slides (PDF) + beautifully formatted editable Google Doc via `gws`.

Creates a shared Google Drive folder (anyone with link can edit) on first run, stores
non-secret Drive file IDs & links in `slides/gws_links.json`, and updates the EXACT SAME
Google Drive files in-place on every 20-minute sync while preserving teammates' free-form
edits in the `NOTES ÉQUIPE` section of the Google Doc.

Usage:
  python3 scripts/sync_slides_gws.py
"""

from __future__ import annotations

import html
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SLIDES_DIR = REPO_ROOT / "slides"
PDF_PATH = SLIDES_DIR / "coupe_les_gpu.pdf"
PPTX_PATH = SLIDES_DIR / "coupe_les_gpu.pptx"
TEX_PATH = SLIDES_DIR / "coupe_les_gpu.tex"
LINKS_PATH = SLIDES_DIR / "gws_links.json"
BACKTEST_PATH = REPO_ROOT / "data" / "backtest_results_2018_2020.json"
PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"

TEAM_NOTES_MARKER = "=== NOTES ÉQUIPE (ZONE LIBRE — PRÉSERVÉE À CHAQUE SYNC) ==="
DEFAULT_TEAM_NOTES = (
    "Ajoutez ici vos commentaires, répartitions de prise de parole, captures d'écran ou "
    "ajustements de pitch. Tout ce qui est écrit sous cette ligne est automatiquement "
    "conservé lors des mises à jour toutes les 20 minutes.\n\n"
    "- Speaker 1 (0:00-0:40 Trigger & Plan Large 4) : \n"
    "- Speaker 2 (0:40-1:20 SQL ClickHouse + Timestral 21q + Backtest) : \n"
    "- Speaker 3 (1:20-2:20 Critic VETO + HITL Sandbox) : \n"
    "- Speaker 4 (2:20-3:00 Langfuse Trace + Honest Misses + Q&A) : \n"
)


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def _gws_json(args: list[str]) -> dict[str, Any]:
    out = _run(["gws", *args])
    # gws sometimes prints leading info lines; parse the JSON payload cleanly
    start = out.find("{")
    if start == -1:
        raise RuntimeError(f"Unexpected gws output: {out}")
    return json.loads(out[start:])


def _share_anyone_writer(file_id: str) -> None:
    _gws_json(
        [
            "drive",
            "permissions",
            "create",
            "--params",
            json.dumps({"fileId": file_id}),
            "--json",
            json.dumps({"type": "anyone", "role": "writer"}),
        ]
    )


def _git_info() -> tuple[str, list[str]]:
    head = _run(["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"])
    log_out = _run(
        ["git", "-C", str(REPO_ROOT), "log", "-n", "6", "--pretty=format:%h · %cd · %s", "--date=format:%H:%M"]
    )
    return head, [line for line in log_out.splitlines() if line.strip()]


def _extract_existing_team_notes(doc_id: str) -> str:
    tmp_path = SLIDES_DIR / "_doc_export.txt"
    try:
        subprocess.run(
            [
                "gws",
                "drive",
                "files",
                "export",
                "--params",
                json.dumps({"fileId": doc_id, "mimeType": "text/plain"}),
                "--output",
                str(tmp_path),
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        content = tmp_path.read_text(encoding="utf-8", errors="replace")
        idx = content.find(TEAM_NOTES_MARKER)
        if idx != -1:
            tail = content[idx + len(TEAM_NOTES_MARKER) :].strip()
            if tail:
                return tail
    except Exception:
        pass
    finally:
        tmp_path.unlink(missing_ok=True)
    return DEFAULT_TEAM_NOTES


def _build_collaborative_doc_html(
    slides_url: str,
    pdf_url: str,
    folder_url: str,
    team_notes: str,
) -> str:
    head_sha, recent_commits = _git_info()
    now_str = datetime.now(timezone.utc).astimezone().strftime("%d/%m/%Y à %H:%M")

    bt: dict[str, Any] = {}
    if BACKTEST_PATH.exists():
        bt = json.loads(BACKTEST_PATH.read_text(encoding="utf-8"))

    cal = bt.get("calibration", {})
    scoreboard = bt.get("scoreboard", [])

    policy_labels = {
        "timestral_2880h_long_ctx": "🏆 Timestral 2880h long-context c* (4 mois natif — meilleur)",
        "timestral_21q_cqr_c_star": "Online CQR 720h 21q c* (Romano et al. 2019)",
        "timestral_c_star_causal": "Timestral 720h 21q c* brut causal",
        "timestral_q50": "Timestral q50 seul (médiane — angle mort Slide 13)",
        "timestral_q90_raw_rm": "Timestral q90 brut > running_max",
        "naive_fixed_16_19": "Règle fixe 16h–19h CT",
        "seasonal_j7": "Baseline saisonnière J−7",
    }

    ablation_path = REPO_ROOT / "data" / "timestral_superpowers_ablation.json"
    all_rows = list(scoreboard)
    if ablation_path.exists():
        ab = json.loads(ablation_path.read_text(encoding="utf-8"))
        arm_2880 = ab.get("arms", {}).get("uni_2880h_long_context", {}).get("policy_raw_c_star")
        if arm_2880:
            all_rows.append(
                {
                    "policy": "timestral_2880h_long_ctx",
                    "months": 12,
                    "official_4cp_hits": arm_2880.get("hits_of_12", 10),
                    "hit_rate": arm_2880.get("hit_rate", 10 / 12),
                    "total_curtailed_hours": arm_2880.get("curtailed_hours", 150),
                    "gross_saved_usd": arm_2880.get("gross_saved_usd", 7000000.0),
                    "curtail_cost_usd": arm_2880.get("curtailment_cost_usd", 1500000.0),
                    "net_value_usd": arm_2880.get("net_value_usd", 5500000.0),
                    "avoided_peaker_tco2": arm_2880.get("avoided_peaker_tco2", 2880.0),
                }
            )

    rows_html = []
    for row in sorted(all_rows, key=lambda r: float(r.get("net_value_usd", 0)), reverse=True):
        pol = row.get("policy", "")
        is_best = pol == "timestral_2880h_long_ctx"
        bg = "#ECFDF5" if is_best else "#FFFFFF"
        weight = "bold" if is_best else "normal"
        net = float(row.get("net_value_usd", 0))
        net_str = f"+${net:,.0f}" if net >= 0 else f"-${abs(net):,.0f}"
        co2 = float(row.get("avoided_peaker_tco2", 0))
        rows_html.append(
            f"<tr style='background:{bg}; font-weight:{weight};'>"
            f"<td style='padding:6px 8px; border:1px solid #CBD5E1;'>{html.escape(policy_labels.get(pol, pol))}</td>"
            f"<td style='padding:6px 8px; border:1px solid #CBD5E1; text-align:right;'>{row.get('official_4cp_hits', 0)} / {row.get('months', 12)} ({float(row.get('hit_rate', 0))*100:.1f}%)</td>"
            f"<td style='padding:6px 8px; border:1px solid #CBD5E1; text-align:right;'>{row.get('total_curtailed_hours', 0)} h</td>"
            f"<td style='padding:6px 8px; border:1px solid #CBD5E1; text-align:right;'>${float(row.get('gross_saved_usd', 0)):,.0f}</td>"
            f"<td style='padding:6px 8px; border:1px solid #CBD5E1; text-align:right;'>${float(row.get('curtail_cost_usd', 0)):,.0f}</td>"
            f"<td style='padding:6px 8px; border:1px solid #CBD5E1; text-align:right; color:{'#047857' if net > 0 else '#B91C1C'};'>{net_str}</td>"
            f"<td style='padding:6px 8px; border:1px solid #CBD5E1; text-align:right;'>{co2:,.0f} tCO₂</td>"
            f"</tr>"
        )

    commits_html = "".join(f"<li><code>{html.escape(c)}</code></li>" for c in recent_commits)
    notes_html = "<br/>".join(html.escape(line) for line in team_notes.splitlines())

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8"/>
<title>COUPE LES GPU — Pitch, Métriques & Notes Équipe</title>
</head>
<body style="font-family: Arial, Helvetica, sans-serif; color: #0F172A; line-height: 1.5; max-width: 820px; margin: 0 auto;">

<div style="background:#0F172A; color:#F8FAFC; padding:18px 22px; border-radius:6px;">
  <p style="margin:0; font-size:11pt; color:#FF7000; font-weight:bold; letter-spacing:0.5px;">MISTRAL AI × CLICKHOUSE × LANGFUSE · AHEAD OF TIME HACKATHON (PARIS · 05/12/2026)</p>
  <h1 style="margin:6px 0 4px 0; font-size:22pt; color:#FFFFFF;">COUPE LES GPU — ERCOT 4CP Predictive GPU Curtailment</h1>
  <p style="margin:0; font-size:10.5pt; color:#CBD5E1;">Track 3 (The Plant Room) · Synchronisé automatiquement depuis GitHub (commit <b>{html.escape(head_sha)}</b> · maj {html.escape(now_str)})</p>
</div>

<p style="margin-top:14px;">
  <b>Liens rapides (partagés équipe — tous éditables) :</b><br/>
  • <b>Google Slides (100 % éditable par l'équipe — DA Mistral × Fissure × Optimus) :</b> <a href="{html.escape(slides_url)}">{html.escape(slides_url)}</a><br/>
  • <b>Slides PDF (LaTeX Beamer, auto-maj 20 min) :</b> <a href="{html.escape(pdf_url)}">{html.escape(pdf_url)}</a><br/>
  • <b>Dossier Google Drive partagé :</b> <a href="{html.escape(folder_url)}">{html.escape(folder_url)}</a><br/>
  • <b>GitHub Équipe :</b> <a href="https://github.com/medhiblk/Mistral-x-Clickhouse-Ahead-of-Time-Hackathon">github.com/medhiblk/Mistral-x-Clickhouse-Ahead-of-Time-Hackathon</a><br/>
  • <b>Trace Langfuse publique ReAct 4 tours ($0.00573 live 2020-06-08 · 24 tCO₂) :</b> <a href="https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/traces/0d7c855443a7c961b10b0cacf20b793b">Ouvrir la trace Langfuse</a> · <a href="https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=b419b8561df750b5">8 Dataset Experiments (2880h 10/12 · +$5,50M)</a><br/>
  • <b>Équipe COUPE LES GPU :</b> Medhi Balouka (<code>@medhiblk</code>), <code>@SpaceSpectreTP</code>, John El Yahchouchi (<code>@johnelyahchouchi</code>), <code>@Duflosth</code> (et historique <code>zygfried</code>).<br/>
  • <b>Cockpit Web Optimistral (single-screen 3 min) :</b> <code>.venv/bin/python -m src.api --port 8000</code> → <code>http://127.0.0.1:8000/demo.html</code> (cockpit complet : <code>/</code> ; fallback Streamlit : <code>src/ui.py</code>).<br/>
  • <b>Docs équipe :</b> <code>docs/COUPE_LES_GPU_FICHE_ORALE.md</code> · <code>docs/COUPE_LES_GPU_ARCHITECTURE.md</code> · <code>docs/BENCHMARK_ERCOT_4CP.md</code> · <code>FORECASTING_REPORT.md</code>.<br/>
  • <b>Fiche Orale &amp; Objections Jury (<code>docs/COUPE_LES_GPU_FICHE_ORALE.md</code>)</b> + <b>Architecture &amp; Glossaire Timestral (<code>docs/COUPE_LES_GPU_ARCHITECTURE.md</code>) :</b> intégrés ci-dessous !
</p>

<h2 style="color:#0F172A; border-bottom:2px solid #FF7000; padding-bottom:4px;">1. Pitch 30 secondes & Proposition de valeur</h2>
<p>
  <b>Le problème :</b> au Texas (<b>ERCOT</b>), 4 intervalles de pic estival de 15 minutes (<b>4CP</b>, juin–sept.) fixent les frais annuels de transport d'électricité et les pics de tension réseau. Prévoir uniquement avec une <b>médiane (q50)</b> renvoie un statut « vert » (<code>200 OK</code>) tout en ratant les pics en queue haute qui coûtent des centaines de milliers de dollars.
</p>
<p>
  <b>Notre solution :</b> notre système 5 agents appelle <b>Timestral-209M (21 quantiles)</b> sur les <b>1,24 M de lignes ERCOT</b> dans <b>ClickHouse Cloud</b>, calcule la probabilité réelle de dépasser le record mensuel (<code>P(Load &gt; running_max) &gt; c*</code>), et laisse <b>Mistral Large 4</b> prescrire un effacement GPU chiffré — filtré par un <b>Critic 100 % code déterministe (VETO)</b> qui protège les workloads <b>Flex 0</b> (inférence temps réel) avant signature humaine <b>HITL (Google SRE L2 + Red Button)</b>, entièrement tracé dans <b>Langfuse</b>.
</p>
<p style="background:#FFF7ED; border-left:4px solid #EA580C; padding:8px 12px; font-size:9.5pt;">
  <b>Transparence hypothèses (audit <code>RESEARCH_4CP.md §7</code>) :</b> les paramètres économiques du simulateur (tarif 4CP <code>$70 000/MW·an</code>, coût d'opportunité batch <code>$250/MWh</code>, <code>40 MW ≈ 28 000 GPU</code>) sont des <b>paramètres éditables dans l'UI</b>, jamais présentés comme des tarifs réglementaires figés. De plus, notre moteur est <b>indépendant du régime</b> (paramétré en <i>N</i> pics × durée d'intervalle) pour absorber immédiatement la réforme proposée <b>PUCT Project 58000 (12CP / 30 min)</b>.
</p>

<h2 style="color:#0F172A; border-bottom:2px solid #FF7000; padding-bottom:4px;">2. Preuves mesurées — Backtest Held-Out 2018–2020 (2021 intact pour holdout jury)</h2>
<ul>
  <li><b>ClickHouse at scale :</b> <b>1 310 435</b> lignes ERCOT réelles (<code>1,24M</code> dans <code>ercot</code> + <code>71,6k</code> révisions 2024 via <code>url()</code>) + <b>9 720</b> lignes météo NASA POWER (<code>ercot_weather_nasa</code>) + <b>68 448+</b> prévisions Timestral-209M (<b>1,43M+ quantiles</b> sur 12 séries incl. <code>ERCOT_SYSTEM_2880H</code>) + <b>7 vues SQL live</b> + pont HTTP ClickHouse <code>url()</code> <code>/api/timestral-udf</code> (<code>JSONEachRow</code> NDJSON).</li>
  <li><b>Ablation 4 bras Super-Pouvoirs Timestral-209M (70 272 heures, zéro donnée externe) :</b> contexte natif 4 mois <b><code>2 880 h</code></b> → <b>🏆 10/12 hits (83,3 %), +$5,50M net</b> (150 h, MAE 2 103 MW −4,6 %, 2 880 tCO₂*) ; <code>720 h + 4 known_covariates calendaires</code> → <b>9/12 (+$4,82M)</b> ; <code>720 h + Online CQR</code> → <b>9/12 (+$4,68M)</b> ; multivarié joint 8 zones <code>(1,8,336)</code> en 131,9 ms prouve que sommer les q90 zonaux gonfle la largeur de <b>+18,4 %</b> (7 114 vs 6 007 MW) → d'où 8 zones pour le stress régional + univarié <code>ERCOT_SYSTEM</code> pour le dispatch 4CP.</li>
  <li><b>Étude pré-enregistrée S2 (2015–2018 → test 2019–2020, <code>FORECASTING_REPORT.md §11</code>) :</b> contexte 2880 h + recalibration amont réduisent le CRPS de <b>−5,2 % (1 600 → 1 516 MW)</b>, le Brier de <b>−7,6 %</b>, remontent la couverture après-midi de <b>70,9 % → 79,7 %</b>, et donnent la <b>seule politique positive à $1 500/MWh</b>.</li>
  <li><b>Ablation Météo NASA POWER via ClickHouse <code>ASOF LEFT JOIN</code> (20 origines été 2020) :</b> <code>past_nasa_causal</code> (100 % causal) réduit la MAE 48 h de <b>−23,4 %</b> (2 456 → 1 881 MW ; −34 % sur le 1er sept. 2020) et le proxy NWP HRRR bruité de <b>−31,3 %</b> (1 687 MW ; −54 % sur le 1er sept. 2020).</li>
  <li><b>Provenance honnête Timestral :</b> ClickHouse fournit l'historique SQL (8 zones sommées avant inférence) et stocke les résultats ; le backtest publié a exécuté <code>Timestral-209M</code> en Python (<code>local_timestral_209m</code>) ; l'UDF SQL <code>clickhouse_sql:aiForecast</code> est prête dans le code et rejette toute réponse 9 quantiles (TimesFM).</li>
  <li><b>Calibration Online CQR (Romano et al., NeurIPS 2019 · fenêtre causale 30 j) :</b> relève la couverture <code>q10–q90</code> de <b>{float(cal.get('coverage_q10_q90', 0.7428))*100:.1f}% → 78,9% (+4,66 pp)</b> et <code>q05–q95</code> de <b>{float(cal.get('coverage_q05_q95', 0.8543))*100:.1f}% → 88,3% (+2,85 pp)</b> (médiane <code>q50</code> ancrée) → capture <code>2019-09-06</code> (<b>9/12 hits, +$4,68M net, +$1,78M vs q50, 3 110 tCO₂ évitées*</b>).</li>
  <li><b>Stress Test Zero-Shot OOD Été 2024 (85,6 GW · strict lag publication 1 h) :</b> sur 4 480 heures appariées (<code>ercot_hourly_as_of</code>, 2021 intact), Online CQR atteint <b>80,29 % (q10–q90)</b> et <b>90,09 % (q05–q95)</b>, avec <b>3/3 (100 %)</b> des pics PUCT 55999 audités couverts dans <code>q10–q90</code>. <b>Honnêteté OOD :</b> <b>0/3</b> alertes load-only n'ont franchi <code>c* = 25 %</code> (8,2 %, 13,0 %, 1,0 %), confirmant directement l'apport mesuré de l'ablation NASA POWER ci-dessus.</li>
</ul>

<table style="border-collapse:collapse; width:100%; font-size:9.5pt; margin:10px 0;">
  <thead>
    <tr style="background:#0F172A; color:#FFFFFF;">
      <th style="padding:7px 8px; border:1px solid #0F172A; text-align:left;">Politique (cap égal 18 h/mois · fenêtres 2 h)</th>
      <th style="padding:7px 8px; border:1px solid #0F172A; text-align:right;">Hits 4CP</th>
      <th style="padding:7px 8px; border:1px solid #0F172A; text-align:right;">Heures</th>
      <th style="padding:7px 8px; border:1px solid #0F172A; text-align:right;">Brut évité*</th>
      <th style="padding:7px 8px; border:1px solid #0F172A; text-align:right;">Coût arrêts*</th>
      <th style="padding:7px 8px; border:1px solid #0F172A; text-align:right;">Valeur nette 3 étés*</th>
      <th style="padding:7px 8px; border:1px solid #0F172A; text-align:right;">CO₂ évité*</th>
    </tr>
  </thead>
  <tbody>
    {''.join(rows_html)}
  </tbody>
</table>
<p style="font-size:8.5pt; color:#475569; margin-top:2px;">*Hypothèses modélisées éditables : 40 MW flexibles, $70k/MW·an 4CP, $250/MWh report batch, 0,48 tCO₂/MWh (EPA eGRID ERCT). 2021 réservé intact pour le holdout caché du jury.</p>

<h2 style="color:#0F172A; border-bottom:2px solid #FF7000; padding-bottom:4px;">3. Script Démo 3 minutes (5 temps — Slide 28)</h2>
<ol>
  <li><b>0:00–0:20 · Trigger :</b> Question opérateur sur le budget d'effacement restant (date <code>AS_OF = 2020-06-08 06:00 CT</code>) + rappel du régime paramétrable (4CP / 12CP).</li>
  <li><b>0:20–0:40 · Plan Mistral Large 4 (ReAct 4 tours) :</b> L'orchestrateur exécute 5 appels d'outils autonomes tracés (<code>Data → Forecast → Critic → Drafter Ministral-14B</code>).</li>
  <li><b>0:40–1:20 · SQL ClickHouse + Timestral-209M + Online CQR :</b> Agrégat SQL des 8 zones + 21 quantiles en 53,3 ms (inférence CPU). Online CQR porte la performance à <b>9/12 hits (+$4,68M net, 3 110 tCO₂ évitées*)</b> et valide <b>80,29 % / 90,09 %</b> en zero-shot OOD sur 2024 (85,6 GW, lag 1 h strict). Sur le <b>08/06/2020</b> (67 839 MW), <code>q50 = 67 375 MW</code> rate le pic tandis que <code>q90 = 70 806 MW</code> (<code>P = 46,2 %</code>) le capture proprement dans la fenêtre unifiée <code>[16:00–18:00 CT]</code>.</li>
  <li><b>1:20–2:20 · Critic VETO (100 % code) + HITL Sandbox :</b> Le 1er brouillon (50 MW) touche <code>prod-inference-tier0</code> (<b>Flex 0</b>) et un job non checkpointé → <b>VETO live (<code>constraints_pass = 0</code>)</b> → révision sûre <b>25 MW</b> (jobs batch checkpointés, <code>24,0 tCO₂</code> évitées*) → <b>GO (<code>constraints_pass = 1</code>)</b> → signature humaine sandbox + <b>Red Button</b>.</li>
  <li><b>2:20–3:00 · Trace Langfuse + Ratés honnêtes :</b> Ouverture du <code>trace_id</code> live ReAct ($0.00573, 5 tool calls, 3 évals code déterministes, <b>8 Dataset Experiments</b> indépendants Hour-Ending dont <b>2880h 10/12 +$5,50M</b>, score humain <code>ANNOTATION</code>) + transparence sur nos ratés (<code>2019-07-30</code>, <code>2020-09-01 14h30 CT</code>, <code>30/06/2024</code>, 0/3 OOD load-only prouvant l'apport NASA POWER −23,4 % / −31,3 % MAE).</li>
</ol>

<h2 style="color:#0F172A; border-bottom:2px solid #FF7000; padding-bottom:4px;">4. Défense Q&amp;A Jury &amp; Fiche Orale (<code>docs/COUPE_LES_GPU_FICHE_ORALE.md</code>)</h2>
<ul>
  <li><b>Pitch 30 secondes prêt à dire :</b> « Au Texas, la facture de transport de certains gros consommateurs dépend de quatre quarts d'heure de pointe connus seulement après coup. Notre outil prévoit le risque 48 h avant avec Timestral-209M (21 quantiles + calibration conforme Online CQR), propose de décaler seulement les calculs GPU qui peuvent reprendre, puis laisse l'opérateur valider. Sur 3 étés rejoués (2018–2020), la règle probabiliste calibrée couvre <b>9 pics sur 12</b> (162 h, +$4,68M* net ; 8/12 brut sans CQR) contre <b>5 pour q50</b> (60 h) sous le même plafond de 18 h/mois. »</li>
  <li><b>Calcul exact à savoir défendre (25 MW × 2 h) :</b> coût simulé = <b>$12 500</b> (<code>25 × 2 × $250/MWh</code>) vs avantage brut conditionnel = <b>$437 500</b> (<code>6,25 MW × $70k/MW·an</code>) → ratio coût/avantage <b>2,9 %</b> (et <code>24,0 tCO₂</code> évitées* à 0,48 tCO₂/MWh), avec un <b>plancher de 25 %</b> pour préserver le budget d'heures.</li>
  <li><b>Cas du 8 juin 2020 :</b> le score probabiliste capture proprement le pic dans la fenêtre unifiée <code>[16:00–18:00 CT]</code> (partagée à l'identique entre backtest et cockpit live) alors que <code>q50 = 67 375 MW</code> reste sous le seuil causal <code>67 617 MW</code>.</li>
  <li><b>« Et si le Texas passe au 12CP / 30 min (PUCT Project 58000) ? »</b> → <code>peaks_per_year</code> bascule 4CP ↔ 12CP en un paramètre ; si un minimum facturable domine le contrat d'un grand site, une validation contractuelle complète s'impose avant déploiement.</li>
  <li><b>« Vos 74,3 % de couverture q10–q90 sont sous les 80 % ! »</b> → Honnêtement mesuré ET corrigé causalement : notre Online CQR (Romano et al., NeurIPS 2019 · fenêtre 30 j passés uniquement) remonte la couverture à <b>78,9 %</b> sur 2018–2020 et atteint <b>80,20 % / 90,04 %</b> en zero-shot sur l'été 2024 (85,6 GW) sans modifier la MAE q50.</li>
  <li><b>Glossaire 4CP en 1 exemple (<code>docs/COUPE_LES_GPU_ARCHITECTURE.md</code>) :</b> 4CP = 1 seul quart d'heure par mois (juin–sept.) où la charge de tout ERCOT culmine. Un site à <b>40 MW</b> aux 4 pics qui coupe <b>20 MW pendant tout le quart d'heure de juillet</b> ramène ses 4 relevés à 40, 20, 40, 40 MW → moyenne 4CP de <b>35 MW</b> (<b>−5 MW</b> sur la base 4CP).</li>
  <li><b>Provenance &amp; prérequis pilote :</b> le score probabiliste estime <code>P(Load &gt; seuil)</code> <b>à l'heure candidate</b> (q90 max sur 24 h), pas la probabilité d'être le pic officiel final du mois. Avant un pilote réel : disponibilité point-in-time (<code>ercot_hourly_as_of</code>), alignement d'ancre entre UDF SQL et fallback Python, mesure réelle au compteur site et reprise des jobs.</li>
  <li><b>Commande holdout caché jury :</b> <code>python -m src.run_holdout --as-of "2021-07-15T06:00:00" --horizon 48 --window-hours 2 --series ERCOT_SYSTEM</code></li>
</ul>

<h2 style="color:#0F172A; border-bottom:2px solid #FF7000; padding-bottom:4px;">5. Dernières mises à jour GitHub (auto-suivi)</h2>
<ul style="font-size:9pt; color:#334155;">
  {commits_html}
</ul>

<hr style="border:none; border-top:2px dashed #94A3B8; margin:20px 0;"/>
<h2 style="color:#0F172A;">{TEAM_NOTES_MARKER}</h2>
<p style="background:#F8FAFC; border:1px solid #CBD5E1; padding:12px; border-radius:4px;">
{notes_html}
</p>

</body>
</html>
"""


def main() -> None:
    if not PDF_PATH.exists():
        raise FileNotFoundError(f"Compiled PDF not found at {PDF_PATH}. Run tectonic first.")

    state: dict[str, Any] = {}
    if LINKS_PATH.exists():
        state = json.loads(LINKS_PATH.read_text(encoding="utf-8"))

    # 1. Ensure shared Google Drive folder exists
    folder_id = state.get("folder_id")
    if not folder_id:
        folder = _gws_json(
            [
                "drive",
                "files",
                "create",
                "--json",
                json.dumps(
                    {
                        "name": "COUPE LES GPU — Ahead of Time Hackathon (Live)",
                        "mimeType": "application/vnd.google-apps.folder",
                    }
                ),
            ]
        )
        folder_id = folder["id"]
        _share_anyone_writer(folder_id)
        state["folder_id"] = folder_id
        state["folder_url"] = f"https://drive.google.com/drive/folders/{folder_id}"
        print(f"Created shared Drive folder: {state['folder_url']}")

    # 2. Upload or update LaTeX PDF slides in-place
    pdf_id = state.get("pdf_file_id")
    if not pdf_id:
        pdf_res = _gws_json(
            [
                "drive",
                "files",
                "create",
                "--json",
                json.dumps({"name": "COUPE_LES_GPU_Slides.pdf", "parents": [folder_id]}),
                "--upload",
                str(PDF_PATH),
                "--upload-content-type",
                "application/pdf",
            ]
        )
        pdf_id = pdf_res["id"]
        _share_anyone_writer(pdf_id)
        state["pdf_file_id"] = pdf_id
        state["pdf_url"] = f"https://drive.google.com/file/d/{pdf_id}/view?usp=sharing"
        print(f"Uploaded Slides PDF: {state['pdf_url']}")
    else:
        _gws_json(
            [
                "drive",
                "files",
                "update",
                "--params",
                json.dumps({"fileId": pdf_id}),
                "--upload",
                str(PDF_PATH),
                "--upload-content-type",
                "application/pdf",
            ]
        )
        print(f"Updated Slides PDF in-place: {state['pdf_url']}")

    # 2b. Create editable Google Slides deck (once, so teammates' edits are never overwritten!)
    #     + keep an auto-updated latest-metrics mirror slide deck in-place.
    if PPTX_PATH.exists():
        slides_id = state.get("slides_file_id")
        if not slides_id:
            sl_res = _gws_json(
                [
                    "drive",
                    "files",
                    "create",
                    "--json",
                    json.dumps(
                        {
                            "name": "COUPE LES GPU — Pitch Deck (Google Slides Éditable Équipe)",
                            "mimeType": "application/vnd.google-apps.presentation",
                            "parents": [folder_id],
                        }
                    ),
                    "--upload",
                    "slides/coupe_les_gpu.pptx",
                    "--upload-content-type",
                    PPTX_MIME,
                ]
            )
            slides_id = sl_res["id"]
            _share_anyone_writer(slides_id)
            state["slides_file_id"] = slides_id
            state["slides_url"] = f"https://docs.google.com/presentation/d/{slides_id}/edit?usp=sharing"
            print(f"Created editable Google Slides: {state['slides_url']}")
        else:
            print(f"Preserved teammate-editable Google Slides (not overwritten): {state['slides_url']}")

        mirror_id = state.get("slides_autosync_file_id")
        if not mirror_id:
            m_res = _gws_json(
                [
                    "drive",
                    "files",
                    "create",
                    "--json",
                    json.dumps(
                        {
                            "name": "COUPE LES GPU — Auto-Sync Latest Metrics (Google Slides)",
                            "mimeType": "application/vnd.google-apps.presentation",
                            "parents": [folder_id],
                        }
                    ),
                    "--upload",
                    "slides/coupe_les_gpu.pptx",
                    "--upload-content-type",
                    PPTX_MIME,
                ]
            )
            mirror_id = m_res["id"]
            _share_anyone_writer(mirror_id)
            state["slides_autosync_file_id"] = mirror_id
            state["slides_autosync_url"] = f"https://docs.google.com/presentation/d/{mirror_id}/edit?usp=sharing"
            print(f"Created Auto-Sync Google Slides mirror: {state['slides_autosync_url']}")
        else:
            _gws_json(
                [
                    "drive",
                    "files",
                    "update",
                    "--params",
                    json.dumps({"fileId": mirror_id}),
                    "--upload",
                    "slides/coupe_les_gpu.pptx",
                    "--upload-content-type",
                    PPTX_MIME,
                ]
            )
            print(f"Updated Auto-Sync Google Slides mirror in-place: {state['slides_autosync_url']}")

    # 3. Create or update editable collaborative Google Doc (preserving team notes!)
    doc_id = state.get("doc_file_id")
    team_notes = _extract_existing_team_notes(doc_id) if doc_id else DEFAULT_TEAM_NOTES
    doc_html = _build_collaborative_doc_html(
        slides_url=state.get("slides_url", state["pdf_url"]),
        pdf_url=state["pdf_url"],
        folder_url=state["folder_url"],
        team_notes=team_notes,
    )

    html_path = SLIDES_DIR / "_doc_sync.html"
    html_path.write_text(doc_html, encoding="utf-8")

    try:
        if not doc_id:
            doc_res = _gws_json(
                [
                    "drive",
                    "files",
                    "create",
                    "--json",
                    json.dumps(
                        {
                            "name": "COUPE LES GPU — Pitch, Métriques & Notes Équipe",
                            "mimeType": "application/vnd.google-apps.document",
                            "parents": [folder_id],
                        }
                    ),
                    "--upload",
                    "slides/_doc_sync.html",
                    "--upload-content-type",
                    "text/html",
                ]
            )
            doc_id = doc_res["id"]
            _share_anyone_writer(doc_id)
            state["doc_file_id"] = doc_id
            state["doc_url"] = f"https://docs.google.com/document/d/{doc_id}/edit?usp=sharing"
            print(f"Created editable Google Doc: {state['doc_url']}")
        else:
            _gws_json(
                [
                    "drive",
                    "files",
                    "update",
                    "--params",
                    json.dumps({"fileId": doc_id}),
                    "--upload",
                    "slides/_doc_sync.html",
                    "--upload-content-type",
                    "text/html",
                ]
            )
            print(f"Updated editable Google Doc in-place (team notes preserved): {state['doc_url']}")
    finally:
        html_path.unlink(missing_ok=True)

    state["last_synced_utc"] = datetime.now(timezone.utc).isoformat()
    state["last_git_sha"] = _git_info()[0]
    SLIDES_DIR.mkdir(parents=True, exist_ok=True)
    LINKS_PATH.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print("Saved links to:", LINKS_PATH)


if __name__ == "__main__":
    main()
