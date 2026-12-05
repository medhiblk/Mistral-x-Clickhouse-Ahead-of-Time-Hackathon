# Ahead of Time Hackathon — Catalogue Complet (22 Idées Vérifiées · Grille 100 pts)

> **Event :** Mistral × ClickHouse — *Ahead of Time* (Paris, samedi 5 décembre 2026)  
> **Règle d'or :** *Forecast what's coming with **Timestral** (appelé depuis ClickHouse SQL), then prescribe what to do about it with **Mistral Large 4** (avec incertitude `q10/q50/q90`, Critic SQL, HITL & traces Langfuse).*  
> **Timing réel :** Team registration fermée à **12h30** · Hard stop **16h00** (~4h de build à 2 devs).

📄 **Explorateur interactif + Mode Slides (HTML clair, filtres par vague & grille 100 pts)** : [`ideas/index.html`](ideas/index.html)

---

## 1. Grille Officielle du Jury (100 pts) & Rôle Exact des Agents

| Critère | Poids | Ce qui rapporte le maximum de points |
|---|---:|---|
| **Forecast & prescription quality** | **25 pts** | Backtest held-out sur fenêtre non vue, baseline battue, décision d'expert, **honnêteté sur les misses** |
| **Multi-agent design** | **25 pts** | Rôles clairs (`Data`, `Forecast`, `Critic` ancré dans SQL/backtest, `Drafter`) + **arrêt HITL avant action risquée** |
| **Observability & evaluation** | **20 pts** | Chaque run tracé dans **Langfuse**, **≥ 1 eval scorée métier** (anti-*"green infra, wrong decision"*), coût + latence visibles |
| **ClickHouse at scale** | **15 pts** | SQL qui fait le heavy lifting, plein de séries, **prévisions (`q10/q50/q90`, `run_id`, `langfuse_trace_id`) persistées** |
| **Decision & impact** | **15 pts** | Prescription concrète d'opérateur avec les quantiles directement dans la décision |

### Pourquoi les agents sont indispensables (60 pts/100 en dépendent)
**Timestral** ne sort que des nombres (`q10/q50/q90`). Les **4 agents orchestrés par Mistral Large 4** transforment ces quantiles en décision sûre, contextualisée et vérifiée :
1. **Mistral Large 4 (Orchestrator)** : Planifie quelles séries amont/aval + règles métier croiser et synthétise la prescription avec `q10/q50/q90`.
2. **Data Agent (ClickHouse SQL + Contexte)** : Tire l'historique propre **et** le contexte hors-série que Timestral ignore (arrêtés VigiEau, Launch Commit Criteria, breaking changes OSV, règles CE 1/2005, coûts d'erreur asymétriques).
3. **Forecast Agent (Timestral via SQL)** : Exécute Timestral depuis ClickHouse SQL, calcule la baseline (Omori-Utsu, Persistance, Seasonal Naive) et persiste tous les quantiles + `langfuse_trace_id`.
4. **Critic Agent (Garde-fou SQL — zéro rubber-stamping)** : Audite la calibration du backtest sur cette série précise et bloque les pièges métier mortels (aspersion par vent sec, vent sol calme mais Max-Q 200 hPa rouge, houle longue `15 s` à `1,4 m`, sonde figée, baisse week-end CI).
5. **Drafter Agent + HITL / Sandbox** : Génère l'ordre prêt à signer (`PENDING_APPROVAL` dans ClickHouse), bloque toute exécution irréversible sans validation humaine et trace tout dans **Langfuse**.

```mermaid
flowchart LR
    T[Trigger / Incident] --> O[Mistral Large 4 Orchestrator]
    O --> D[Data Agent<br/>ClickHouse SQL + Contexte]
    O --> F[Forecast Agent<br/>Timestral via SQL]
    D --> C[Critic Agent<br/>Backtest & Veto Physique/Légal]
    F --> C
    C -->|Capteur mort / biais| D
    C -->|Validé| R[Drafter Agent<br/>Prescription q10/q50/q90]
    R --> H{Human-in-the-Loop<br/>Sandbox Approval}
    F --> CH[(ClickHouse<br/>Raw + Forecasts + Runs)]
    R --> CH
    O -.-> LF[Langfuse<br/>Traces + Cost + Domain Eval]
```

---

## 2. Matrice Globale — 22 Idées Vérifiées (Zéro-Auth)

| # | Projet | Vague | Source ouverte (zéro auth) | Ingestion | Faisabilité 4h | Jury Est. | Verdict |
|---:|---|---|---|---:|---:|---:|---|
| **1** | **NAPPE-ZERO** | 🌾 Farming | Hub'Eau Piézométrie (`1 700` capteurs TR) + API VigiEau + Open-Meteo `ET₀` | **8 min** | **8.5 / 10** | **96 / 100** | 🏆 **#1 Global : capteurs réels FR + loi État** |
| **2** | **OMORI-PULSE** | ⚡ Frontière | USGS Earthquake FDSN CSV (`40` failles / `400k` séismes) | **< 5 min** | **9.0 / 10** | **95 / 100** | 🏆 **Bat la loi d'Omori-Utsu en SQL !** |
| **3** | **PATCHLAG × SLOPSQUAT-ZERO** | ⚡ Cyber | ClickPy Live (`3.7T` rows) + `github_events` + OSV.dev | **< 2 min** | **9.5 / 10** | **95 / 100** | 🏆 **Zéro risque data + 15/15 ClickHouse** |
| **4** | **GEL-OPS** | 🌾 Farming | Open-Meteo ERA5 + AROME `1.5 km` (`120` coteaux Grands Crus) | **3 min** | **9.0 / 10** | **94 / 100** | 🍷 **Gel avril 2021 (2 Md€) + veto aspersion** |
| **5** | **HARVEST-SHOCK** | 🌾 Farming | Open-Meteo (`80` bassins mondiaux) + NASA POWER + FRED CSV | **7 min** | **9.0 / 10** | **94 / 100** | 🌍 **Choc cacao 2024 + anti-fausse diversif.** |
| **6** | **SCRUB-GUARD** | 🚀 Spatial | Open-Meteo `200/250/300 hPa` (`15` spatioports) + GOES Protons | **< 3 min** | **9.5 / 10** | **94 / 100** | 🚀 **Top Spatial : zéro friction + Max-Q** |
| **7** | **SWELL-LOCK** | ⚡ Océan | NOAA NDBC (`120` bouées live `.txt`, 10m–1h) | **10 min** | **9.0 / 10** | **94 / 100** | 🌊 **Physique pure houle amont→aval + P&L** |
| **8** | **THERMO-HERD** | 🌾 Farming | Open-Meteo (`200` bassins élevage EU = `2.2M` lignes) | **5 min** | **9.5 / 10** | **93 / 100** | 🐄 **2,2M lignes en 5m + loi CE 1/2005 THI** |
| **9** | **LASERCOM-SWITCH** | 🚀 Spatial | Open-Meteo Multi-Cloud (`30` stations ESA/JPL) + CelesTrak EO | **< 4 min** | **9.5 / 10** | **93 / 100** | 🛰️ **Cirrus 1550nm + Handover 100 Gbps** |
| **10** | **ORBIT-DRAG ZERO** | 🚀 Spatial | CelesTrak `SW-All` + `SATCAT` (`60k`) + `GP` (`10k` sats) | **< 5 min** | **8.5 / 10** | **92 / 100** | ☄️ **Astromécanique LEO + 38 Starlink 2022** |
| **11** | **OXY-TIDE** | 🌾 Farming | USGS NWIS Estuaires (`150` bouées O₂ dissous) + Open-Meteo Marine | **8 min** | **8.5 / 10** | **91 / 100** | 🦪 **Anoxie nocturne aquaculture + loi Henry** |
| **12** | **SPORE-INTERCEPT** | 🌾 Farming | Open-Meteo AROME `1.5 km` + NASA POWER (`100` vignobles) | **3 min** | **9.0 / 10** | **91 / 100** | 🍇 **Mildiou 2023 + veto ZNT 19 km/h & Cu** |
| **13** | **BIO-HORIZON (SEWERSIGNAL)** | ⚡ Bio | CDC NWSS (`1 500+` stations eaux usées, 3 virus) | **5 min** | **9.0 / 10** | **91 / 100** | 🧬 **10–14j d'avance réelle sur urgences** |
| **14** | **NEGAPRICE-COMPUTE** | ⚡ Énergie×IA | Energy-Charts ISE (`15` pays EU) + Open-Meteo | **8 min** | **8.5 / 10** | **91 / 100** | ⚡ **Migrer clusters GPU sur prix négatifs** |
| **15** | **REEF-THERM** | ⚡ Océan | NOAA CoastWatch ERDDAP `dhw_5km` (`40` zones) | **< 5 min** | **9.0 / 10** | **91 / 100** | 🪸 **Canicules marines & fermes aquacoles** |
| **16** | **FLASHCAT / CRUE J+2** | 🛡️ Benchmark | Hub'Eau (`3 000` stations TR) + Géorisques | **15 min** | **9.5 / 10** | **91 / 100** | 🛡️ **Backtest crue amont→aval irréfutable** |
| **17** | **CHOKEPOINT ZERO** | ⚡ Géopo | IMF PortWatch (`28` détroits + `2 000` ports + GDACS) | **5 min** | **8.5 / 10** | **90 / 100** | 🌍 **Suez / Bab el-Mandeb / Panama** |
| **18** | **IONO-LOCK** | 🚀 Spatial | GFZ `Hp30` 30-min + NOAA GOES X-ray + GloTEC (`5k`) | **< 8 min** | **8.5 / 10** | **89 / 100** | 📡 **Sauve drones BVLOS & tracteurs RTK** |
| **19** | **HELIOS-L1** | 🛡️ Benchmark | NOAA DSCOVR L1 live + CelesTrak TLE + NASA OMNI | **15 min** | **9.0 / 10** | **89 / 100** | ☀️ **Flux sonde L1 live + replay G5 2024** |
| **20** | **BGP-SHIELD** | ⚡ Infra | IODA Georgia Tech (`bgp`, `ping-slash24`, `merit-nt` 5m) | **12 min** | **8.0 / 10** | **87 / 100** | 🔌 **War-room NOC & câbles sous-marins** |
| **21** | **WHITEWALL** | ⚡ Alpin | SLF IMIS Suisse (`180` sommets) + Open-Meteo Archive | **18 min** | **7.5 / 10** | **84 / 100** | 🏔️ **Tirs GAZEX & cols alpins (5 déc)** |
| **22** | **PLASMA SHIELD** | 🛡️ Benchmark | FAIR-MAST S3 Zarr (tokamak) | **60+ min** | **6.0 / 10** | **82 / 100** | ⚠️ **Trop risqué en 4h (parsing Zarr)** |

---

## 3. 🌾 VAGUE FARMING & GLOBAL FOOD SYSTEMS (6 nouvelles idées vérifiées)

### 3.1 `NAPPE-ZERO` — Aquifer War Room *(8.5/10 · 96/100 — #1 Global)*
- **Pitch :** Ingérer les vrais piézomètres temps réel français (Hub'Eau), croiser `ET₀` et les arrêtés préfectoraux officiels **VigiEau** en SQL, prédire le basculement en arrêté "Crise" **21 jours avant la préfecture** et arbitrer les tours d'eau nocturnes par bassin.
- **Data vérifiée (zéro auth, 8 min) :** Hub'Eau Piézométrie (`https://hubeau.eaufrance.fr/api/v1/niveaux_nappes/chroniques` & `chroniques_tr`, 300 piézomètres × 5 ans = 550k lignes) + **VigiEau** (`https://api.vigieau.beta.gouv.fr/api/zones?lon=...&lat=...&profil=exploitation&zoneType=SOU`) + Open-Meteo `et0_fao_evapotranspiration`.
- **Timestral + Backtest & Honest Miss :** Prédit `niveau_nappe_eau` (m NGF) à **J+21** (`q10/q50/q90`). Backtest held-out : **Crise 2022–2023 Roussillon (66) & Poitou-Charentes (79/86)**. *Miss assumé :* les nappes karstiques réactives décrochent en 48h sur pompages collectifs non télémétrés (segmenté honnêtement en SQL vs nappes inertielles).
- **Critic & Eval Langfuse (`vigieau_legal_compliance_score`) :** Interroge VigiEau en live + vérifie `VPD < 1,0 kPa` ; score `0` si l'agent prescrit une irrigation diurne illégale (10h–20h en `alerte_renforcee`) ou à forte perte évaporative.
- **Prescription exacte (HITL OUGC) :**
  > *"Piézomètre `08605X0012/F` (Pliocène du Roussillon, seuil Crise 14,20 m) : Timestral prévoit à J+21 **14,12 m (`q50`)**, **`q10 = 13,78 m`**, `q90 = 14,45 m` (68 % de risque Crise). Contrôle Critic VigiEau : `alerte_renforcee` (10h–20h interdit). Lissez le maïs de **-30 %** dès demain (-42 000 m³/sem) et sanctuarisez 18 mm/sem **exclusivement en goutte-à-goutte nocturne 23h–05h (`VPD < 0,7 kPa`)** pour les vergers."*

### 3.2 `GEL-OPS` — Bouclier Thermique Grands Crus *(9.0/10 · 94/100)*
- **Pitch :** Prédire le gel radiatif au ras du sol à H+48 sur **120 coteaux Grands Crus** (Chablis, Côte de Nuits, Saint-Émilion, Champagne) et arbitrer l'allumage des bougies antigel (4 000 €/ha/nuit) — tout en mettant un **VETO physique** sur l'aspersion suicidaire par vent sec.
- **Data vérifiée (zéro auth, 3 min) :** Open-Meteo ERA5 Archive (`temperature_2m`, `dew_point_2m`, `soil_temperature_0_to_7cm`, `wind_speed_10m`, 345k lignes) + Météo-France **AROME 1,5 km** (`api.open-meteo.com/v1/meteofrance`).
- **Backtest & Honest Miss :** **Gel noir des 7–8 avril 2021** (~2 Md€ perdus, cutoff 5 avril 18h). *Miss assumé :* les fonds de combe topographiques (< 200 m) descendent de -2 °C sous la maille ERA5/AROME.
- **Critic & Eval Langfuse (`frost_physics_safety_score`) :** Calcule la température humide (`wet_bulb`, formule de Stull en SQL) ; score `0` si l'agent prescrit l'aspersion quand `wind > 10 km/h` et `RH < 65%` (le gel évaporatif tue les bourgeons plus vite que le froid seul !).
- **Prescription exacte (HITL Viticulteur) :**
  > *"Chablis Grand Cru Les Clos (4,2 ha fond de combe) : Timestral prévoit à 05h00 **-1,4 °C (`q50`)**, **`q10 = -3,1 °C`** (seuil létal -2,0 °C), `q90 = +0,2 °C`. **VETO Critic aspersion** (`wind = 14 km/h`, `wet_bulb = -4,6 °C`). Déployez **350 bougies/ha** (16 170 € vs 399 000 € exposés) ; **NE PAS allumer** sur les 6,8 ha haut de coteau (`q10 = -0,8 °C`, 26 180 € économisés)."*

### 3.3 `HARVEST-SHOCK` — Chocs Cacao / Café / Céréales à J+42 *(9.0/10 · 94/100)*
- **Pitch :** Agréger l'agro-climatologie quotidienne des **80 bassins vitaux mondiaux** (cacao Côte d'Ivoire/Ghana, café Brésil, blé Ukraine/Midwest) en alertes de stress hydrique/VPD à 6 semaines pour prescrire couverture à terme et diversification avant les flambées de prix.
- **Data vérifiée (zéro auth, 7 min) :** Open-Meteo Archive (`et0`, `soil_moisture_7_to_28cm`, `vapour_pressure_deficit`, 80 bassins × 7 ans) + NASA POWER Agroclimatology + **FRED Direct CSV** (`PCOCOUSDM;PCOFFOTMUSDM;PWHEAMTUSDM;PMAIZMTUSDM`).
- **Backtest & Honest Miss :** **Choc historique du Cacao 2023–2024** (3 200 $/t → > 9 500 $/t). *Miss assumé :* Timestral capte la rupture climatique 6 semaines avant, mais sous-estime le pic spot > 10 000 $/t amplifié par le virus *Swollen Shoot* et le *short squeeze* ICE.
- **Critic & Eval Langfuse (`phenology_and_correlation_eval`) :** Vérifie en SQL que le stress tombe en phase sensible (floraison/nouaison) et calcule `corr()` inter-bassins pour **interdire une fausse diversification** (Côte d'Ivoire → Ghana corrélés > 0,85) au profit de l'Équateur.
- **Prescription exacte (HITL Direction Achats) :**
  > *"Ceinture Cacao Afrique de l'Ouest (58% offre mondiale) : déficit hydrique J+42 à **-118 mm (`q50`)**, **`q90 = -164 mm`** en nouaison → tension cacao projetée à **6 450 $/t (`q50`)** [`q10`: 5 100 — **`q90`: 8 200 $/t**]. Verrouillez 65% de Q2 via futures (120 t, couverture +210 k€ contre `q90`) et lancez un RFQ de 25% vers l'Équateur (bassin Guayas hors stress, `q90`: -18 mm)."*

### 3.4 `THERMO-HERD` — Stress Thermique Élevage THI & Loi CE 1/2005 *(9.5/10 · 93/100)*
- **Pitch :** Prédire à H+72 l'indice **THI** et le seuil légal **30 °C (Règlement CE 1/2005 & Arrêté Canicule 13h–18h)** sur **200 bassins d'élevage européens** (`2,2M` lignes ingérées en 5 min !) pour décaler les convois d'animaux vivants, activer la brumisation et ajuster les rations.
- **Data vérifiée (zéro auth, 5 min) :** Open-Meteo Archive & Forecast batch POST (`200` bassins NUTS-3 × 15 mois estivaux = **2,2M lignes**) + calcul SQL natif du THI NRC et des heures sans récupération nocturne (`THI >= 68`).
- **Backtest & Honest Miss :** Canicule d'août 2023 / août 2025 (France / Vallée du Pô). *Miss assumé :* nuit pré-frontale lourde à 26 °C / 92% RH où `T < 30 °C` mais THI nocturne dépasse `q90`.
- **Critic & Eval Langfuse (`welfare_compliance_eval`) :** Score `0` si l'agent valide un transport entre 13h–18h avec `T_q90 > 30 °C` ou ignore une nuit tropicale sans récupération (`min_night_THI >= 68`).
- **Prescription exacte (HITL Abattoir / Coopérative) :**
  > *"Bassin Vendée–Deux-Sèvres (420k volailles, 85k bovins) : pic THI demain 16h à **81,4 (`q50`)** [`q10`: 77,2 — **`q90`: 85,1**], min nocturne 71,8 et `T_max q90 = 33,6 °C` (interdiction légale 13h–18h). Basculez les 14 convois sur **02h00–06h30**, activez brumisation dès 09h et ration électrolytes 48h (~94 k€ sauvés) ; routine normale sur Finistère Nord (`q90` = 69,4)."*

### 3.5 `OXY-TIDE` — Anoxie Nocturne Aquaculture & Estuaires *(8.5/10 · 91/100)*
- **Pitch :** Prédire à H+72 les chutes mortelles d'oxygène dissous (`< 2,0 mg/L`) sur **150 bouées estuariennes réelles USGS** (Chesapeake, Puget Sound, Floride, Golfe) pour prescrire oxygénation d'urgence ou récolte anticipée avant mortalité massive nocturne.
- **Data vérifiée (zéro auth, 8 min) :** USGS NWIS (`https://waterservices.usgs.gov/nwis/iv/?format=json&siteType=ES&parameterCd=00300,00010,00095`, 15 min → horaire) + Open-Meteo Marine.
- **Critic & Eval Langfuse (`aquaculture_asymmetric_utility`) :** Vérifie en SQL la **loi de Henry** (O₂ max physique) et rejette toute alerte issue d'une **sonde figée** (`stddevPop(do) = 0` sur 6h) ; pénalise 5× plus un faux négatif d'hypoxie nocturne.
- **Prescription exacte (HITL Ferme Marine) :**
  > *"Station Chesapeake–Choptank (`01491000`) : O₂ prévu demain 04h00 à **2,4 mg/L (`q50`)**, **`q10 = 1,5 mg/L`** critique, `q90 = 3,2 mg/L`. Activez aérateurs de fond dès 21h00 (1 800 € vs 420 000 € de biomasse) et soumettez à validation une récolte anticipée de 35% des poches Est ; routine normale à l'embouchure (`q10 > 4,1 mg/L`)."*

### 3.6 `SPORE-INTERCEPT` — Biocontrôle Mildiou H+72 & Zéro-Lessivage *(9.0/10 · 91/100)*
- **Pitch :** Prédire heure par heure à H+72 l'explosion du Mildiou (Règle des 3-10 + humectation foliaire en SQL) sur 100 vignobles pour diviser par 3 les fongicides tout en bloquant les pulvérisations illégales par vent > 19 km/h (ZNT) ou lessivées par l'orage.
- **Data vérifiée (zéro auth, 3 min) :** Open-Meteo Archive (backtest épidémie **Bordeaux juin 2023**) + AROME 1,5 km + NASA POWER.
- **Critic & Eval Langfuse (`phyto_compliance_and_washoff_score`) :** Score `0` si vent > 19 km/h (illégal ZNT), pluie `q90` < 6h (lessivage nappe) ou dépassement plafond cuivre Bio UE `4 kg/ha/an`.
- **Prescription exacte (HITL Chef de Culture) :**
  > *"Saint-Émilion Merlot Nord (12,4 ha, cuivre saison 1,8/4,0 kg) : Indice Mildiou H+48 à **78/100 (`q50`)**, **`q90 = 94`** (orage H+36 `q90 = 24 mm`). **VETO Critic** créneau 14h–18h (`rafales 26 km/h` > ZNT 19 km/h). Appliquez 350 g/ha cuivre + biocontrôle **demain 05h00–08h30** (`wind = 7 km/h`, 6h séchage) ; suspendez sur 18 ha Cabernet Sud (`q90 = 42`)."*

---

## 4. 🚀 VAGUE SPATIALE (4 nouvelles idées vérifiées)

### 4.1 `SCRUB-GUARD` — Fenêtres de Tir Spatial & Jet-Stream 200 hPa *(9.5/10 · 94/100)*
- **Pitch :** Prédire à H+72 le cisaillement jet-stream (200–300 hPa, zone Max-Q), la convection `CAPE` et les protons GOES sur **15 spatioports mondiaux** pour décider **GO / NO-GO avant remplissage cryogénique** (0,5–2 M$ sauvés par scrub).
- **Data vérifiée (zéro auth, < 3 min) :** `historical-forecast-api.open-meteo.com` (`200/250/300 hPa`, 15 spatioports, 260k lignes) + NOAA GOES `integral-protons-7-day.json`.
- **Critic & Eval Langfuse (`lcc_violation_recall_score`) :** Score `0` si l'agent dit "GO" sur vent sol calme alors que `wind_200hPa_q90 > 48 m/s` (*"green ground, blown-up Max-Q"*).
- **Prescription exacte (HITL Launch Director) :**
  > *"Cap Canaveral LC-39A T0 demain 14h UTC : vent sol calme (`q50`: 6,2 m/s), mais jet-stream 200 hPa prévu à 43 m/s (`q10`: 34, **`q90`: 54 m/s** > limite Max-Q 48 m/s) ; **NO-GO remplissage LOX/RP-1 à T-12h** et report J+1 13h35 UTC (`q90`: 36 m/s)."*

### 4.2 `LASERCOM-SWITCH` — Liens Laser 100 Gbps & Optique vs SAR *(9.5/10 · 93/100)*
- **Pitch :** Prévoir cirrus (`cloud_cover_high`) et turbulence sur **30 stations optiques LaserCom** (ESA Tenerife, Calar Alto, DLR, JPL…) pour router les downlinks 100 Gbps et basculer le tasking d'Optique vers **Radar SAR**.
- **Data vérifiée (zéro auth, < 4 min) :** Open-Meteo `historical-forecast-api` (50 sites / 500k+ lignes) + CelesTrak EO `gp.php?GROUP=resource&FORMAT=JSON`.
- **Critic & Eval Langfuse (`link_availability_vs_wasted_pass_score`) :** Croise passage orbital + *site diversity* ; rejette tout handover où `cloud_cover_high_q90 > 25%`.
- **Prescription exacte (HITL Mission Control) :**
  > *"Passage 04h15 UTC (180 Go) : Tenerife OGS prévu à `cloud_cover_high` 42% (`q10`: 15%, **`q90`: 78%**) ; re-routez le lien 100 Gbps vers **Calar Alto** (`q90`: 12%, `wind_200hPa q90`: 21 m/s) et basculez la cible en **SAR**."*

### 4.3 `ORBIT-DRAG ZERO` — Astromécanique LEO & Décroissance Orbitale *(8.5/10 · 92/100)*
- **Pitch :** Prévoir la traînée thermosphérique LEO (200–550 km) pour prescrire reboosts `delta-v` et orientation *edge-on* (backtest sur les **38 Starlink détruits en février 2022**).
- **Data vérifiée (zéro auth, < 5 min) :** CelesTrak `SW-All.csv` (1957–2026) + `satcat.csv` (60k objets) + `gp.php?GROUP=active&FORMAT=JSON` (10k sats actifs avec `BSTAR`, 1 téléchargement unique).
- **Critic & Eval Langfuse (`orbit_survival_asymmetry_score`) :** Pénalise 10× un faux négatif sur une coquille `< 320 km` en déploiement vs un coût ergols minimal.
- **Prescription exacte (HITL FDO) :**
  > *"Coquille 280–340 km sur 72h : traînée +38% (`q10`: +18%, **`q90`: +82%**) ; passez 14 satellites en *edge-on*, programmez reboost +12 km (`0,65 m/s`) sur les 6 unités `BSTAR > 4e-4`, reportez l'insertion 48h."*

### 4.4 `IONO-LOCK` — Scintillation Ionosphérique, GPS-RTK & Drones BVLOS *(8.5/10 · 89/100)*
- **Pitch :** Prédire à H+24 la dérive ionosphérique (`Hp30` / TEC / X-ray) faisant décrocher le GPS centimétrique RTK des tracteurs autonomes et drones offshore.
- **Data vérifiée (zéro auth, < 8 min) :** GFZ Potsdam `Hp30_ap30_complete_series.txt` (30-min) + NOAA GOES `xrays-7-day.json` + GloTEC `geojson_2d_urt.json` (5 184 cellules).
- **Critic & Eval Langfuse (`gnss_safety_margin_eval`) :** Interdit vols BVLOS / semis RTK si `q90(erreur_RTK) > 15 cm` pendant le pic d'ionisation diurne (11h–16h solaire).

---

## 5. ⚡ VAGUE FRONTIÈRES & CYBER-PHYSIQUE (9 idées vérifiées) + 🛡️ 3 Benchmarks

- **`OMORI-PULSE` (9.0/10 · 95/100)** — **USGS FDSN CSV** (`40` failles / `400k` séismes, `< 5 min`) : battre la loi analytique d'**Omori-Utsu** (codée en SQL ClickHouse !) sur Noto 2024 / Turquie 2023 pour décider la réouverture d'hôpitaux & tunnels (`max_mag q90`, eval `critical_reopening_safety_eval`).
- **`PATCHLAG × SLOPSQUAT-ZERO` (9.5/10 · 95/100)** — **ClickPy Live (`3.7T` rows)** + `github_events` + OSV.dev (`< 2 min`) : prédire la demi-vie de CVE CI/CD à J+14 + détecter le *slopsquatting* IA (`0` repo GitHub, `92% ci=true`) avec quarantaine Artifactory `DRY_RUN` (eval `cve_quarantine_precision`).
- **`SWELL-LOCK` (9.0/10 · 94/100)** — **NOAA NDBC** (`120` bouées `.txt`, `10 min`) : propagation physique houle amont→aval (+24/+48h), rotations offshore CTV (80 k€/j) & couverture paramétrique *Weather-Standby* (eval `marine_safety_and_period_awareness`, piège houle longue `DPD > 13s`).
- **`NEGAPRICE-COMPUTE` (8.5/10 · 91/100)** — **Fraunhofer Energy-Charts ISE** (`15` pays EU, `8 min`) : prédire les cascades de prix électriques négatifs pour migrer des runs d'entraînement GPU IA (12 MW) et charger des batteries BESS (eval `net_arbitrage_pnl_eval`).
- **`BIO-HORIZON / SEWERSIGNAL` (9.0/10 · 91/100)** — **CDC NWSS** (`1 500+` stations eaux usées, 3 virus, `5 min`) : prédire la saturation urgences 10–14j avant, antiviraux `q90` vs lits pédiatriques `q50` (eval `surge_triage_clinical_validity`).
- **`REEF-THERM` (9.0/10 · 91/100)** — **NOAA CoastWatch ERDDAP `dhw_5km`** (`40` zones, `< 5 min`) : vagues de chaleur marines & récoltes aquacoles anticipées (eval `thermal_threshold_leadtime_eval`).
- **`CHOKEPOINT ZERO` (8.5/10 · 90/100)** — **IMF PortWatch** (`28` détroits + `2 000` ports + GDACS, `5 min`) : propagation de congestion Suez/Bab el-Mandeb/Panama → Tanger-Med/Rotterdam (eval `reroute_economic_regret`).
- **`BGP-SHIELD` (8.0/10 · 87/100)** — **IODA Georgia Tech** (`bgp` + `ping-slash24` + `merit-nt` 5m, `12 min`) : cascades câbles sous-marins & diff ExaBGP Sandbox (eval `multi_signal_corroboration`).
- **`WHITEWALL` (7.5/10 · 84/100)** — **SLF IMIS Suisse** (`180` sommets live 5 déc, `18 min`) : plaques à vent & tirs GAZEX / cols alpins (eval `avalanche_wind_loading_check`).
- **Benchmarks Open Data :** `FLASHCAT / CRUE J+2` (Hub'Eau `3 000` stations TR, 9.5/10 · 91/100), `HELIOS-L1` (NOAA DSCOVR L1 live + G5 mai 2024, 9.0/10 · 89/100), `PLASMA SHIELD` (FAIR-MAST Zarr, 6.0/10 · 82/100).

---

## 6. Top 5 Finalistes à Trancher en 2 Minutes (avant 11h40)

| Profil recherché | Projet champion | Pourquoi il gagne aujourd'hui (avant 16h00) |
|---|---|---|
| 🏆 **Plafond Jury Absolu (Farming + France)** | **`NAPPE-ZERO`** *(96/100)* | Vrais capteurs physiques FR temps réel (Hub'Eau) + vraie API réglementaire de l'État (VigiEau) + crise 2022–2023. |
| 🏆 **100 % Scientifique + Baseline SQL tuée** | **`OMORI-PULSE`** *(95/100)* | Bat la loi analytique d'Omori-Utsu codée en SQL sur séismes USGS réels (Noto 2024) + enjeu hôpitaux/tunnels. |
| 🛡️ **Zéro Risque Data + 15/15 ClickHouse** | **`PATCHLAG × SLOPSQUAT-ZERO`** *(95/100)* | 3,7 trillions de lignes déjà dans ClickHouse (`< 2 min` d'ingestion), twist cybersécurité/IA 2026 imparable. |
| 🚀 **Champion Vague Spatiale** | **`SCRUB-GUARD`** *(94/100)* | Ingestion `< 3 min` garantie (Open-Meteo `200 hPa` + GOES), piège Max-Q *"green ground, red sky"* ultra-visuel. |
| 🌾 **Champion AgTech / Choc Visuel Rapide** | **`GEL-OPS`** *(94/100)* ou **`HARVEST-SHOCK`** *(94/100)* | `GEL-OPS` (3 min, gel avril 2021 2 Md€, veto aspersion mortelle) · `HARVEST-SHOCK` (choc cacao 2024, anti-fausse diversif.). |

---

## 7. Plan Minute par Minute (11h30 → 16h00 · 2 Devs)

| Créneau | Dev A (ClickHouse + Timestral + Backtest) | Dev B (Mistral Large 4 + Langfuse + HITL/UI) |
|---|---|---|
| **11h30–11h50** | Télécharger **Timestral (837 Mo)** + créer ClickHouse Cloud + schémas (`raw`, `forecasts`, `agent_runs`, `sandbox_actions`) | Setup **Langfuse Cloud** + API **Mistral Large 4** + squelette Python `@observe` avec propagation `langfuse_trace_id` |
| **11h50–12h15** | Ingestion async (100+ séries propres) + agrégations SQL + baseline SQL (Omori-Utsu / Persistance) | Implémenter `Data`, `Forecast`, `Critic`, `Drafter` + JSON structuré (`q10/q50/q90`) |
| **12h15–12h30** | 1er appel **Timestral depuis ClickHouse SQL** + persistance `forecasts` | **⚠️ Inscription équipe avant 12h30** + déjeuner rapide |
| **12h30–13h30** | **Backtest held-out** vs Baseline (MAE, Pinball `q90`, coverage) + documenter 1 **honest miss** | Brancher agents sur ClickHouse + coder le **Critic SQL** (check backtest + veto physique/légal) |
| **13h30–14h20** | Requête SQL vedette live + vues matérialisées calibration | **Eval scorée Langfuse** (cas piège *"green infra, wrong decision"*) + workflow **HITL Sandbox** |
| **14h20–15h00** | Intégration end-to-end (5 scénarios réels → ClickHouse + Langfuse coût/latence/eval) | UI claire et sobre (courbe `q10/q50/q90`, tableau backtest, prescription, bouton Approve, lien Langfuse) |
| **15h00–15h30** | **CODE FREEZE 15h15** · Répétition 5-Beat Demo (3m45) + vérif zéro secret | Enregistrer la **courte vidéo de démo** (livrable obligatoire) |
| **15h30–16h00** | Push final GitHub + vérif lien Langfuse + soumission **avant 15h50** | Préparer 3 réponses béton aux questions jury |
