# Idées de Thomas — Ahead of Time Hackathon (Mistral × ClickHouse)

> **Auteur :** Thomas  
> **Angle :** Open Track officiel (*Mobility* & *Farming*) — exploitation native des tables ClickHouse préchargées (`mexico_city_bikes`, `weatherbench_hourly`), **Timestral depuis SQL**, **Mistral Large 4 + Mistral Small** (arbitrage coût/latence visible dans Langfuse), **Critic SQL anti-*"green infra, wrong decision"*** et **HITL / Sandbox**.

---

## Idée 1 — `GRID-REBALANCE` *(Open Track : Mobility · 100 % sur leurs tables ClickHouse préchargées `39M` lignes)*

### Pourquoi les sponsors vont adorer
On utilise **directement leurs 2 tables déjà chargées dans leur cluster ClickHouse** : `mexico_city_bikes` (**39 millions de lignes**, 494 stations, 2011–2022) jointe en SQL avec `weatherbench_hourly` (déjà préchargée aussi). **Zéro minute d'ingestion** : 100 % du temps est investi sur ClickHouse SQL à grande échelle, Timestral, les 4 agents Mistral, les evals Langfuse et un backtest irréfutable.

### Le pitch (loin du "dashboard vélo")
Un **copilot d'opérations logistiques de flotte** qui prédit à **H+24** le **déséquilibre net (départs − retours, `q10 / q50 / q90`)** sur les 494 stations pour prescrire la **tournée exacte des camions de rééquilibrage** avant que les stations ne tombent à 0 vélo (pénurie) ou 100 % pleines (retours impossibles).

### Alignement sur la grille 100 pts (Mistral × ClickHouse × Langfuse)
- **ClickHouse at scale (15 pts)** : Agrégation SQL live sur **39M de lignes** (494 séries horaires + calcul de pénurie/saturation par fenêtre + jointure météo `weatherbench_hourly` + stockage de tous les forecasts avec `run_id` & `langfuse_trace_id`).
- **Timestral + Backtest held-out (25 pts)** : Les flux de mobilité urbaine ont une double saisonnalité (heure de pointe + jour de semaine + météo) où Timestral zero-shot bat proprement une baseline naïve en held-out.
- **Multi-agents Mistral Large 4 + Mistral Small (25 pts)** : **Mistral Large 4** orchestre et rédige la prescription finale ; un **modèle Mistral plus léger** exécute `Data` / `Critic` → arbitrage coût/latence visible directement dans Langfuse.
- **Critic SQL & Eval Langfuse (`rebalance_waste_and_stockout_eval`, 20 pts)** : Un agent naïf envoie un camion remplir le centre à 18h ; le **Critic** croise la pluie (`weatherbench_hourly`) et les jours fériés mexicains pour **bloquer les tournées inutiles** et concentrer la couverture `q90` uniquement sur les hubs métro/événements.
- **Decision & Impact + HITL (15 pts)** : Ordre de tournée des camions soumis à validation du Dispatcher avant exécution sandbox.

### Prescription exacte (avec `q10 / q50 / q90` + HITL)
> *« Déployez 3 camions dès 06h30 sur le corridor Reforma–Polanco pour injecter **42 vélos/station (couverture `q90`)** avant le pic de 08h30, mais limitez à **18 vélos (`q50`)** sur Roma Sud où `weatherbench` annonce une averse à 17h. Ordre de tournée bloqué en validation Dispatcher (HITL). »*

---

## Idée 2 — `NAPPE-ZERO` *(Open Track : Farming · `weatherbench_hourly` préchargée + APIs publiques françaises live)*

### Pourquoi les sponsors vont adorer
On attaque frontalement l'un des **4 domaines officiels de l'Open Track (`Farming`)** sur un vrai problème sociétal français ultra-concret (les arrêtés préfectoraux sécheresse), en croisant dans **ClickHouse Cloud** (`ASOF JOIN`) les **300+ vrais piézomètres temps réel Hub'Eau**, la météo (`weatherbench_hourly` / Open-Meteo `ET₀`), et l'**API officielle VigiEau** du gouvernement.

### Le pitch
Prédire **21 jours avant la préfecture** le basculement des nappes phréatiques en arrêté **« Crise »** et arbitrer les **tours d'eau nocturnes** par bassin pour éviter les coupures brutales qui détruisent les vergers, tout en bloquant les arrosages diurnes illégaux ou évaporés.

### Sources ouvertes vérifiées (zéro-auth, ~8 min d'ingestion)
- **Hub'Eau Piézométrie (temps réel & historique validé)** : `https://hubeau.eaufrance.fr/api/v1/niveaux_nappes/chroniques` & `chroniques_tr` (~550k mesures sur 300 piézomètres actifs)
- **VigiEau (restrictions légales officielles en direct)** : `https://api.vigieau.beta.gouv.fr/api/zones?lon=...&lat=...&profil=exploitation&zoneType=SOU`
- **Météo & Évapotranspiration (`ET₀` / `VPD`)** : `weatherbench_hourly` (préchargée ClickHouse) + Open-Meteo Archive (`et0_fao_evapotranspiration`, `vapour_pressure_deficit`)

### Alignement sur la grille 100 pts (Mistral × ClickHouse × Langfuse)
- **ClickHouse at scale (15 pts)** : `ASOF JOIN` piézomètres × météo + calcul SQL des seuils décennaux de crise (`quantileExact(0.10)`) + persistance complète des forecasts (`q10/q50/q90`, `run_id`, `langfuse_trace_id`).
- **Timestral + Backtest held-out (25 pts)** : Prédit `niveau_nappe_eau` (m NGF) à **J+21** ; backtest held-out sur la **crise hydrique 2022–2023 (Roussillon 66 & Poitou-Charentes 79/86)** + *honest miss* documenté sur les nappes karstiques réactives / pompages collectifs non télémétrés.
- **Multi-agents Mistral Large 4 + Mistral Small (25 pts)** : `Mistral Large 4` orchestre et rédige le plan de tour d'eau OUGC (bloqué en HITL) ; un petit modèle Mistral exécute `Data` / `Critic` → coût/latence optimisé dans Langfuse.
- **Critic SQL & Eval Langfuse (`vigieau_legal_compliance_score`, 20 pts)** : Le Critic interroge **VigiEau** en live et vérifie le `VPD` diurne → **VETO automatique** si un agent propose d'arroser entre 10h et 20h en `alerte_renforcee` (illégal + 35 % évaporé) et impose le goutte-à-goutte nocturne.
- **Decision & Impact + HITL (15 pts)** : Plan de tour d'eau coopératif en attente de signature humaine (OUGC / gestionnaire de bassin).

### Prescription exacte (avec `q10 / q50 / q90` + HITL)
> *« Piézomètre `08605X0012/F` (Pliocène du Roussillon, seuil Crise 14,20 m) : Timestral prévoit à J+21 **14,12 m (`q50`)**, **`q10 = 13,78 m`**, **`q90 = 14,45 m`** (68 % de risque Crise). **VETO Critic VigiEau** : zone en `alerte_renforcee` (10h–20h interdit). Lissez le maïs de **-30 %** dès demain (-42 000 m³/sem) et sanctuarisez 18 mm/sem **exclusivement en goutte-à-goutte nocturne (23h–05h, `VPD < 0,7 kPa`)** pour les vergers. Validation OUGC requise. »*

---

## Comparatif Rapide (pour choisir en équipe)

| Critère | `GRID-REBALANCE` (Mobility) | `NAPPE-ZERO` (Farming) |
|---|---|---|
| **Données** | `mexico_city_bikes` (`39M` rows) + `weatherbench_hourly` **déjà préchargées** | Hub'Eau Piézométrie + API **VigiEau** + `weatherbench` / Open-Meteo `ET₀` |
| **Temps d'ingestion** | **0 min** | ~8 min |
| **Atout principal** | Zéro risque data, 100 % focus sur agents / backtest / Langfuse | Vrais capteurs FR + vraie API légale État, impact maximal à Paris |
| **Eval Langfuse clé** | `rebalance_waste_and_stockout_eval` | `vigieau_legal_compliance_score` |
