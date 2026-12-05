# Ahead of Time Hackathon — Catalogue d'Idées & Matrice de Décision (100 pts)

> **Event :** Mistral × ClickHouse — *Ahead of Time* (Paris, samedi 5 décembre 2026)  
> **Règle d'or :** *Forecast what's coming with **Timestral** (appelé depuis ClickHouse SQL), then prescribe what to do about it with **Mistral Large 4** (avec incertitude `q10/q50/q90`, HITL & traces Langfuse).*  
> **Timing réel :** Team registration fermée à **12h30** · Hard stop **16h00** (~4h de build à 2 devs) · **Mis à jour en continu** (Vague Farming en cours d'ajout).

📄 **Version interactive (HTML clair, filtres par critères & Mode Slides)** : [`ideas/index.html`](ideas/index.html)

---

## 1. Grille Officielle du Jury (100 points) & Architecture Canonique

| Critère | Poids | Ce qui rapporte le maximum de points |
|---|---:|---|
| **Forecast & prescription quality** | **25 pts** | Backtest held-out sur fenêtre non vue, baseline battue, décision d'expert, **honnêteté sur les misses** |
| **Multi-agent design** | **25 pts** | Rôles clairs (`Data`, `Forecast`, `Critic` ancré dans SQL/backtest, `Drafter`) + **arrêt HITL avant action risquée** |
| **Observability & evaluation** | **20 pts** | Chaque run tracé dans **Langfuse**, **≥ 1 eval scorée métier** (anti-*"green infra, wrong decision"*), coût + latence visibles |
| **ClickHouse at scale** | **15 pts** | SQL qui fait le heavy lifting, plein de séries, **prévisions (`q10/q50/q90`, `run_id`, `langfuse_trace_id`) persistées** |
| **Decision & impact** | **15 pts** | Prescription concrète d'opérateur avec les quantiles directement dans la décision |

```mermaid
flowchart LR
    T[Trigger / Incident] --> O[Mistral Large 4 Orchestrator]
    O --> D[Data Agent<br/>ClickHouse SQL]
    O --> F[Forecast Agent<br/>Timestral via SQL]
    D --> C[Critic Agent<br/>Backtest & SQL Guardrails]
    F --> C
    C --> R[Drafter Agent<br/>Prescription q10/q50/q90]
    R --> H{Human-in-the-Loop<br/>Sandbox Approval}
    F --> CH[(ClickHouse<br/>Raw + Forecasts + Runs)]
    R --> CH
    O -.-> LF[Langfuse<br/>Traces + Cost + Domain Eval]
```

---

## 2. Tableau Comparatif Global — 16 Idées Vérifiées (Zéro-Auth)

| # | Projet | Vague / Thème | Source ouverte (zéro auth) | Ingestion | Faisabilité 4h | Jury Est. | Verdict |
|---:|---|---|---|---:|---:|---:|---|
| **1** | **OMORI-PULSE** | Frontière · Sismologie | USGS FDSN CSV live (40 failles / 400k séismes) | **< 5 min** | **9.0 / 10** | **95 / 100** | 🏆 **Bat la loi d'Omori-Utsu en SQL !** |
| **2** | **PATCHLAG × SLOPSQUAT-ZERO** | Cyber · Supply Chain | ClickPy Live (`3.7T` rows) + `github_events` + OSV.dev | **< 2 min** | **9.5 / 10** | **95 / 100** | 🏆 **Zéro risque data + 15/15 ClickHouse** |
| **3** | **SCRUB-GUARD** | 🚀 Vague Spatiale · Tirs | Open-Meteo `200/250/300 hPa` (15 spatioports) + GOES Protons | **< 3 min** | **9.5 / 10** | **94 / 100** | 🚀 **Top Spatial : zéro friction + Max-Q** |
| **4** | **SWELL-LOCK** | Océan · Offshore / Paramétrique | NOAA NDBC (`120` bouées live `.txt`, 10m–1h) | **10 min** | **9.0 / 10** | **94 / 100** | 🌊 **Physique pure amont→aval + P&L** |
| **5** | **LASERCOM-SWITCH** | 🚀 Vague Spatiale · Optique/SAR | Open-Meteo Multi-Cloud (30 stations ESA/JPL) + CelesTrak EO | **< 4 min** | **9.5 / 10** | **93 / 100** | 🛰️ **Cirrus 1550nm + Handover 100 Gbps** |
| **6** | **ORBIT-DRAG ZERO** | 🚀 Vague Spatiale · LEO Drag | CelesTrak `SW-All` + `SATCAT` (60k) + `GP` (10k sats) | **< 5 min** | **8.5 / 10** | **92 / 100** | ☄️ **Astromécanique pure + 38 Starlink** |
| **7** | **BIO-HORIZON (SEWERSIGNAL)** | Bio · Santé Publique | CDC NWSS (`1 500+` stations eaux usées, 3 virus) | **5 min** | **9.0 / 10** | **91 / 100** | 🧬 **10–14j d'avance réelle sur urgences** |
| **8** | **NEGAPRICE-COMPUTE** | Frontière · Énergie × GPU IA | Energy-Charts ISE (15 pays EU) + Open-Meteo | **8 min** | **8.5 / 10** | **91 / 100** | ⚡ **Migrer clusters GPU sur prix négatifs** |
| **9** | **REEF-THERM** | Frontière · Océan / Aqua | NOAA CoastWatch ERDDAP `dhw_5km` (40 zones) | **< 5 min** | **9.0 / 10** | **91 / 100** | 🪸 **Canicules marines & fermes aquacoles** |
| **10** | **FLASHCAT / CRUE J+2** | Benchmark · Hydrologie | Hub'Eau (`3 000` stations TR) + Géorisques | **15 min** | **9.5 / 10** | **91 / 100** | 🛡️ **Backtest physique irréfutable** |
| **11** | **CHOKEPOINT ZERO** | Géopolitique · Maritime | IMF PortWatch (`28` détroits + `2 000` ports + GDACS) | **5 min** | **8.5 / 10** | **90 / 100** | 🌍 **Effet cinéma mondial (Suez/Panama)** |
| **12** | **IONO-LOCK** | 🚀 Vague Spatiale · GPS-RTK | GFZ `Hp30` 30-min + NOAA GOES X-ray + GloTEC (5k) | **< 8 min** | **8.5 / 10** | **89 / 100** | 📡 **Sauve drones BVLOS & tracteurs RTK** |
| **13** | **HELIOS-L1** | 🚀 Benchmark · Météo Solaire | NOAA DSCOVR L1 live + CelesTrak TLE + NASA OMNI | **15 min** | **9.0 / 10** | **89 / 100** | ☀️ **Flux sonde L1 live + replay G5 2024** |
| **14** | **BGP-SHIELD** | Infra · Backbone Internet | IODA Georgia Tech (BGP + Ping `/24` + Darknet 5m) | **12 min** | **8.0 / 10** | **87 / 100** | 🔌 **War-room NOC & câbles sous-marins** |
| **15** | **WHITEWALL** | Alpin · Avalanches (5 déc) | SLF IMIS Suisse (`180` sommets) + Open-Meteo Archive | **18 min** | **7.5 / 10** | **84 / 100** | 🏔️ **Tirs GAZEX & cols alpins** |
| **16** | **PLASMA SHIELD** | Benchmark · Fusion | FAIR-MAST S3 Zarr (tokamak) | **60+ min** | **6.0 / 10** | **82 / 100** | ⚠️ **Trop risqué en 4h (parsing Zarr)** |

---

## 3. 🚀 VAGUE SPATIALE (4 nouvelles idées vérifiées)

### 3.1 `SCRUB-GUARD` — Fenêtres de Tir Spatial & Cisaillement Jet-Stream 200 hPa *(9.5/10 · 94/100)*
- **Pitch :** Prédire à H+6..H+72 le cisaillement des vents en haute altitude (200–300 hPa, zone Max-Q), la convection orageuse (`CAPE`) et le flux protons GOES sur **15 spatioports mondiaux** pour décider **GO / NO-GO avant le remplissage cryogénique** (0,5 à 2 M$ économisés par scrub évité).
- **Data vérifiée (zéro auth, < 3 min) :** `https://historical-forecast-api.open-meteo.com/v1/forecast` & `api.open-meteo.com/v1/forecast` (`wind_speed_200hPa`, `250hPa`, `300hPa`, `wind_gusts_10m`, `cape` sur Kourou, Cap Canaveral LC-39A, Starbase, Vandenberg, Mahia, Tanegashima…) + `https://services.swpc.noaa.gov/json/goes/primary/integral-protons-7-day.json`.
- **Timestral + Backtest & Honest Miss :** Prédit `wind_speed_200hPa`, cisaillement vertical `|V_200 - V_300|`, rafales sol et `CAPE` (`q10/q50/q90`). Held-out 30j hivernaux sur Cap Canaveral & Kourou. *Miss assumé :* cellules convectives tropicales isolées à Kourou (`CAPE > 2 000 J/kg` en < 2h).
- **Critic & Eval Langfuse (`lcc_violation_recall_score`) :** Vérifie les *Launch Commit Criteria* en SQL ; score `0` si l'agent dit "GO" sur météo sol calme alors que `wind_speed_200hPa_q90 > 48 m/s` (*"green ground, blown-up Max-Q"*).
- **Prescription exacte (HITL Launch Director) :**
  > *"Sur Cape Canaveral LC-39A pour T0 demain 14h00 UTC, le vent sol reste calme (`q50`: 6,2 m/s), mais Timestral prévoit un jet-stream 200 hPa de 43 m/s (`q10`: 34, `q50`: 43, **`q90`: 54 m/s** > limite Max-Q 48 m/s) ; **NO-GO remplissage LOX/RP-1 à T-12h** et glissement vers la fenêtre J+1 13h35 UTC (`q90`: 36 m/s)."*

### 3.2 `LASERCOM-SWITCH` — Liens Laser Espace-Sol 100 Gbps & Arbitrage Optique vs SAR *(9.5/10 · 93/100)*
- **Pitch :** Prévoir la transparence atmosphérique (cirrus `cloud_cover_high`, humidité, turbulence 200 hPa) sur **30 stations optiques LaserCom** (ESA OGS Tenerife, Calar Alto, DLR, JPL…) pour router les downlinks 100 Gbps vers la station dégagée ou basculer le tasking satellite d'Optique vers **Radar SAR** avant le passage orbital.
- **Data vérifiée (zéro auth, < 4 min) :** Open-Meteo `historical-forecast-api` (50 sites × 7 variables = 350 séries / 500k+ lignes) + CelesTrak `https://celestrak.org/NORAD/elements/gp.php?GROUP=resource&FORMAT=JSON`.
- **Timestral + Backtest & Honest Miss :** Prédit `cloud_cover_high` (cirrus qui tuent les liens 1550 nm) et `wind_speed_200hPa` à H+48. *Miss assumé :* bancs de stratus côtiers bimodaux (`0%` ou `100%`) où `q90 - q10` devient critique.
- **Critic & Eval Langfuse (`link_availability_vs_wasted_pass_score`) :** Croise visibilité orbitale + décorrélation géographique (*site diversity*) ; rejette un handover si la station de secours dépasse `cloud_cover_high_q90 > 25%`.
- **Prescription exacte (HITL Mission Control) :**
  > *"Passage EO 04h15 UTC (180 Go) : Tenerife OGS prévu à `cloud_cover_high` 42% (`q10`: 15%, **`q90`: 78%**, risque coupure laser > 65%) ; re-routez le downlink 100 Gbps vers **Calar Alto** (`q90`: 12%, `wind_200hPa q90`: 21 m/s) et basculez la cible en **SAR**."*

### 3.3 `ORBIT-DRAG ZERO` — Astromécanique LEO & Décroissance Orbitale *(8.5/10 · 92/100)*
- **Pitch :** Prévoir l'emballement de la traînée thermosphérique sur les coquilles LEO (200–550 km) pour prescrire rehaussements `delta-v` et mode *edge-on* avant la perte de satellites (backtest sur les 38 Starlink perdus en février 2022).
- **Data vérifiée (zéro auth, < 5 min) :** CelesTrak `SW-All.csv` (1957–2026 : `F10.7`, `Kp`, `Ap`), `satcat.csv` (60 000 objets + `DECAY_DATE`), `gp.php?GROUP=active&FORMAT=JSON` (10 000+ satellites actifs avec `BSTAR`). *(1 seul téléchargement initial !)*
- **Timestral + Backtest & Honest Miss :** Prédit `Ap_avg` et taux de rentrées LEO par coquille à J+14 (`q10/q50/q90`) avec `F10.7_ADJ` / `ISN`. *Miss assumé :* une CME rapide en 48h perce `q50` en fév 2022, prouvant le rôle vital de `q90`.
- **Critic & Eval Langfuse (`orbit_survival_asymmetry_score`) :** Pénalise 10× un faux négatif sur une coquille `< 320 km` en déploiement vs un coût ergols minimal.
- **Prescription exacte (HITL Flight Dynamics Officer) :**
  > *"Coquille 280–340 km sur 72h : traînée thermosphérique prévue à +38% (`q10`: +18%, **`q90`: +82%**) ; passez les 14 satellites en déploiement en orientation *edge-on*, programmez un reboost +12 km (`0,65 m/s`) sur les 6 unités `BSTAR > 4e-4`, reportez l'insertion de 48h."*

### 3.4 `IONO-LOCK` — Scintillation Ionosphérique, GPS-RTK & Drones BVLOS *(8.5/10 · 89/100)*
- **Pitch :** Prédire à H+24 la dérive ionosphérique (`Hp30` / TEC / X-ray) qui fait décrocher le GPS centimétrique RTK des tracteurs autonomes, drones d'inspection offshore et liaisons radio HF.
- **Data vérifiée (zéro auth, < 8 min) :** GFZ Potsdam `Hp30_ap30_complete_series.txt` (30-min multi-années) + NOAA SWPC GOES `xrays-7-day.json` + GloTEC `geojson_2d_urt.json` (5 184 cellules mondiales 10-min).
- **Critic & Eval Langfuse (`gnss_safety_margin_eval`) :** Interdit un vol drone BVLOS ou semis RTK si `q90(erreur_RTK) > 15 cm` aux heures de pic d'ionisation diurne (11h–16h solaire locale).
- **Prescription exacte (HITL Fleet Supervisor) :**
  > *"13h–19h UTC sur latitudes > 45°N : `Hp30` prévu à 5,3 (`q10`: 3,7, **`q90`: 7,0** → dérive RTK jusqu'à 65 cm en `q90`) ; basculez les 42 tracteurs autonomes en guidage caméra/INS à 12h45 UTC et suspendez les 3 vols drones BVLOS jusqu'à 19h30 UTC."*

---

## 4. 🔥 NOUVELLES IDÉES FRONTIÈRES & CYBER-PHYSIQUES (8 idées vérifiées)

### 4.1 `OMORI-PULSE` — Répliques Sismiques Temps Réel vs Loi d'Omori-Utsu *(9.0/10 · 95/100)*
- **Pitch :** **Battre la loi statistique classique d'Omori-Utsu** (codée en SQL ClickHouse comme baseline !) en prédisant en zéro-shot les essaims et répliques sismiques (`event_count` & `max_mag q90`) pour prescrire la réouverture ou l'évacuation d'hôpitaux, tunnels et lignes ferroviaires.
- **Data vérifiée (zéro auth, < 5 min) :** USGS Earthquake FDSN API (`https://earthquake.usgs.gov/fdsnws/event/1/query?format=csv&minmagnitude=2.0`, 40 failles actives / 400k séismes densifiés par `WITH FILL STEP toIntervalHour(6)`).
- **Backtest & Honest Miss :** Noto (janv 2024, M7.5) + Turquie-Syrie (fév 2023, doublet M7.8+M7.5). *Miss assumé :* impossible de prédire un second choc déclencheur M7.5 sur une faille adjacente 9h plus tard — prouve qu'il faut maintenir le protocole tant que `max_mag q90 >= 5.0`.
- **Critic & Eval Langfuse (`critical_reopening_safety_eval`) :** Score `0/10` si l'agent conseille la réouverture d'un hôpital/tunnel alors que `max_mag q90 >= 5.0` ou que `Timestral_q50 > 1.5 × Omori_baseline`.
- **Prescription exacte (HITL Sécurité Civile) :**
  > *"48h après le choc Noto-Est : la loi d'Omori prédit 6 répliques/6h, mais Timestral détecte une persistance d'essaim à 14 répliques/6h (`q10`: 8, **`q90`: 27**) avec `max_mag q90 = 5,4` ; **maintenez la fermeture du tunnel ferroviaire N°3 et des ailes non renforcées de l'hôpital 36h supplémentaires**."*

### 4.2 `PATCHLAG × SLOPSQUAT-ZERO` — Pare-Feu Prédictif PyPI (`3.7T` lignes ClickPy Live) *(9.5/10 · 95/100)*
- **Pitch :** Détourner **ClickPy (`3,7 trillions` de lignes déjà live)** + `github_events` + OSV.dev pour prédire à J+14 la demi-vie de CVE critiques dans les pipelines CI/CD et bloquer le *slopsquatting* IA avant infection des runners.
- **Data vérifiée (zéro auth, < 2 min) :** `sql-clickhouse.clickhouse.com` (`user=demo`, tables `pypi.pypi_downloads_per_day_by_version`, `pypi.pypi`, `github.github_events`) + `https://api.osv.dev/v1/querybatch`.
- **Critic & Eval Langfuse (`cve_quarantine_precision`) :** Bloque une quarantaine brutale si `q90` résiduel > 20% avec *breaking change* actif ou release GitHub légitime (> 500 stars).
- **Prescription exacte (HITL CISO) :**
  > *"CVE `urllib3<2.3` : Timestral prévoit encore **1,42M downloads vulnérables/j à J+10 (`q10`: 1,18M, `q90`: 1,85M)** (gel Docker CI). Ne bloquez PAS le miroir en dur : activez warning proxy + PR sur 14 repos, et mettez en quarantaine sandbox `fast-mcp-router` (+410% au-dessus du `q90`, 0 repo GitHub, 92% `ci=true`)."*

### 4.3 `SWELL-LOCK` — Orchestrateur Offshore & Paramétrique *Weather-Standby* *(9.0/10 · 94/100)*
- **Pitch :** Exploiter le décalage physique de propagation de la houle entre bouées océaniques hauturières et côtières (12–36h d'avance réelle) pour piloter les navires offshore (80 k€/j) et déclencher une couverture paramétrique *Weather-Standby*.
- **Data vérifiée (zéro auth, 10 min) :** NOAA NDBC (`activestations.xml` + `realtime2/{STATION_ID}.txt`, 120 bouées × 45j, 10m–1h).
- **Critic & Eval Langfuse (`marine_safety_and_period_awareness`) :** Score `0` si un run 200 OK autorise un transfert avec `q90(WVHT) > 1.8m` **ou** une houle longue `DPD > 13s` (piège mortel même à `WVHT = 1.4m`).
- **Prescription exacte (HITL Marine Ops) :**
  > *"Annulez la rotation CTV Zone Nord (44013) demain 06h–22h : bouée amont 44011 en houle longue 14 s poussant `WVHT` à 2,1 m (`q50`) et **2,7 m au `q90`** — émettez la pré-notification Weather-Standby (+180 k€ protégés). Maintenez Zone Sud (`q90`: 1,4 m) uniquement de 07h à 13h."*

### 4.4 `NEGAPRICE-COMPUTE` — Prix Électriques Négatifs Europe × Clusters GPU IA & Batteries *(8.5/10 · 91/100)*
- **Pitch :** Prédire à H+48 les cascades de **prix spot électriques négatifs** sur 15 pays européens pour migrer des runs d'entraînement GPU IA (checkpoint → relance sur la zone payée pour consommer) et charger des batteries BESS.
- **Data vérifiée (zéro auth, 8 min) :** Fraunhofer ISE Energy-Charts (`https://api.energy-charts.info/v2/price?bzn=DE-LU&start=...`, 15 zones EU) + Open-Meteo (`shortwave_radiation`, `wind_speed_100m`). *(1 requête GET annuelle par zone.)*
- **Critic & Eval Langfuse (`net_arbitrage_pnl_eval`) :** Calcule le P&L réel (EUR économisés − coûts checkpoint/egress) et sanctionne les bascules *whipsaw* perdantes sous hypothèse `q90`.
- **Prescription exacte (HITL FinOps) :**
  > *"Demain 11h–16h CET : `DE-LU` prévu à -34 €/MWh (`q10`: -68, **`q90`: -6 €/MWh**) contre +48 €/MWh en `IT-North` ; checkpointez à 10h45 les 3 runs d'entraînement (12 MW) vers Francfort (`DE-LU`) et chargez 40 MWh BESS (gain net 5 400 € même en `q90`)."*

### 4.5 `BIO-HORIZON` (`SEWERSIGNAL`) — L'Oracle des Égouts (*Wastewater-to-ICU*) *(9.0/10 · 91/100)*
- **Pitch :** Lire la charge virale des eaux usées de **1 500+ villes** (Grippe A, RSV, SARS-CoV-2) pour prédire la saturation hospitalière **10 à 14 jours AVANT les urgences** et calibrer antiviraux (`q90`) vs lits pédiatriques (`q50`).
- **Data vérifiée (zéro auth, 5 min) :** CDC NWSS Socrata CSV (`j9g8-acpt`, `ymmh-divb`, `45cq-cw4i` sur `data.cdc.gov`) + bonus France SUM'Eau.
- **Critic & Eval Langfuse (`surge_triage_clinical_validity`) :** Distingue RSV (pédiatrie) vs Grippe A (antiviraux/réa) et rejette toute alerte sur dilution pluie ou station isolée `< 20%` pop.
- **Prescription exacte (HITL Direction Médicale) :**
  > *"Bassin Métro Nord (82% pop.) : co-accélération RSV (+58% `q50`, **+94% `q90`** à J+14) et Grippe A. Commandez dès aujourd'hui les antiviraux pour le **`q90`** et préparez 18 lits pédiatriques (`q50`), sans déprogrammer la chirurgie élective avant mardi."*

### 4.6 `REEF-THERM` — Vagues de Chaleur Marines & Mortalité Aquacole *(9.0/10 · 91/100)*
- **Pitch :** Prédire à J+14/+28 le stress thermique océanique (*Degree Heating Weeks — DHW*) sur 40 bassins aquacoles et récifs pour déclencher récoltes anticipées, pompage d'eau profonde ou moratoires de dragage avant mortalité massive.
- **Data vérifiée (zéro auth, < 5 min) :** NOAA CoastWatch ERDDAP `dhw_5km.csv` (`CRW_DHW`, `CRW_HOTSPOT`, `CRW_SST`, 5 km quotidien).
- **Critic & Eval Langfuse (`thermal_threshold_leadtime_eval`) :** Pénalise les alertes tardives (< 5j avant seuil `DHW = 4` ou `8`, trop court pour récolter les cages).
- **Prescription exacte (HITL Ferme Aquacole / Parc Marin) :**
  > *"Cages côtières Tasmanie / GBR Centre à J+14 : `CRW_DHW` prévu à 4,6 °C-semaines (`q10`: 3,4, **`q90`: 6,2** > seuil 4,0) ; avancez de 10j la récolte des 120 t en cages < 8 m, activez le pompage profond à J+3 et suspendez le dragage adjacent."*

### 4.7 `CHOKEPOINT ZERO` — 28 Détroits Maritimes Mondiaux *(8.5/10 · 90/100)*
- **Pitch :** Anticiper à J+14 comment un choc sur l'un des **28 détroits vitaux** (Suez, Bab el-Mandeb, Ormuz, Panama) se propage en vague de congestion sur les ports d'arrivée, et prescrire le reroutage flotte.
- **Data vérifiée (zéro auth, 5 min) :** IMF PortWatch ArcGIS REST API (`Daily_Chokepoints_Data`, `Daily_Ports_Data`, `Disruptions` GDACS).
- **Critic & Eval Langfuse (`reroute_economic_regret`) :** Sanctionne un détour par le Cap (+400 k$ carburant) déclenché sur une baisse saisonnière (Nouvel An chinois).

### 4.8 `BGP-SHIELD` *(8.0/10 · 87/100)* & `WHITEWALL` *(7.5/10 · 84/100)*
- **`BGP-SHIELD`** : IODA Georgia Tech API v2 (`bgp`, `ping-slash24`, `merit-nt` 5 min) → failover BGP/Anycast en Sandbox NOC avec eval `multi_signal_corroboration`.
- **`WHITEWALL`** : WSL/SLF IMIS (180 stations alpines suisses live le 5 déc) + Open-Meteo Archive → tirs GAZEX & cols alpins avec eval `avalanche_wind_loading_check`.

### 4.9 Benchmarks Existants (100 % Open Data)
- **`FLASHCAT / CRUE J+2` (9.5/10 · 91/100)** : Hub'Eau Hydrométrie (`3 000` stations TR) + Géorisques (ICPE/TRI/GASPAR) — onde de crue amont→aval.
- **`HELIOS-L1` (9.0/10 · 89/100)** : NOAA DSCOVR L1 live + CelesTrak TLE + NASA OMNI tempête G5 mai 2024.
- **`PLASMA SHIELD` (6.0/10 · 82/100)** : Tokamak FAIR-MAST S3 Zarr — trop risqué en 4h restantes.

---

## 5. Plan Minute par Minute (11h25 → 16h00 · 2 Devs)

| Créneau | Dev A (ClickHouse + Timestral + Backtest) | Dev B (Mistral Large 4 + Langfuse + HITL/UI) |
|---|---|---|
| **11h25–11h45** | Télécharger **Timestral (837 Mo)** + créer ClickHouse Cloud + schémas SQL (`raw`, `forecasts`, `agent_runs`, `sandbox_actions`) | Setup **Langfuse Cloud** + API **Mistral Large 4** + squelette Python `@observe` avec propagation `langfuse_trace_id` |
| **11h45–12h15** | Ingestion async (100+ séries propres) + agrégations SQL + baseline analytique en SQL (ex. Omori-Utsu ou Persistance) | Implémenter `Data`, `Forecast`, `Critic`, `Drafter` + schémas JSON structurés (`q10/q50/q90`) |
| **12h15–12h30** | 1er appel **Timestral depuis ClickHouse SQL** + persistance `forecasts` | **⚠️ Inscription équipe avant 12h30** + déjeuner rapide |
| **12h30–13h30** | **Backtest held-out** vs Baseline (MAE, Pinball `q90`, coverage) + documenter 1 **honest miss** | Brancher agents sur ClickHouse + coder le **Critic SQL** (check backtest + garde-fou métier) |
| **13h30–14h20** | Requête SQL vedette live + vues matérialisées calibration | **Eval scorée Langfuse** (cas piège *"green infra, wrong decision"*) + workflow **HITL Sandbox** |
| **14h20–15h00** | Intégration end-to-end (5 scénarios réels → ClickHouse + Langfuse coût/latence/eval) | UI claire et sobre (courbe `q10/q50/q90`, tableau backtest, prescription, bouton Approve, lien Langfuse) |
| **15h00–15h30** | **CODE FREEZE 15h15** · Répétition 5-Beat Demo (3m45) + vérif zéro secret | Enregistrer la **courte vidéo de démo** (livrable obligatoire) |
| **15h30–16h00** | Push final GitHub + vérif accès Langfuse + soumission **avant 15h50** | Préparer 3 réponses béton aux questions jury |
