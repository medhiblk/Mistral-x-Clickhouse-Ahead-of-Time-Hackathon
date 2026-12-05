# COUPE LES GPU — ERCOT 4CP Predictive Curtailment Agent

> **Hackathon :** Mistral AI × ClickHouse × Langfuse — *Ahead of Time* (Paris, 5 déc. 2026)  
> **Track officiel :** **Track 3 · The plant room** *(« Related sensors or grid zones together, using weather and schedules — shift load »)*  
> **Angle métier / business :** Énergie, Datacenters IA & *Finance Ops* (sobriété IA + évitement de blackouts + économies 4CP)  
> **Table préchargée :** `ercot` (8 zones météo Texas, horaire, 2004–2021, 1,2M lignes) — **0 minute d'ETL**

---

## 1. Pitch en 30 secondes (alignement équipe & jury)

> **Le problème :** Au Texas (réseau ERCOT), **4 quarts d'heure de pic estival** (un par mois de juin à septembre, règle tarifaire **4CP**) décident à la fois du risque de blackout des ménages, du démarrage des centrales gaz/charbon de pointe, et de **~70 k$/MW·an** de frais de transport sur la facture annuelle d'un datacenter IA — soit **~2,8 M$/an** pour une tranche flexible de **40 MW** (~28 000 GPU), ou jusqu'à **~7,0 M$/an** à l'échelle d'un campus de 100 MW.
>
> **La solution :** Notre système multi-agents prévoit **48 h à l'avance** la charge totale ERCOT via **Timestral-209M (21 quantiles appelés depuis ClickHouse SQL)**, calcule la probabilité réelle de battre le record mensuel 4CP, et propose un **plan d'effacement GPU chiffré en dollars nets** — filtré par un **Critic 100 % code** qui bloque tout job non checkpointé ou sous SLA strict, puis soumis à **validation humaine (HITL)** avant exécution sandbox.

### Pourquoi Texas (ERCOT) et pas l'Europe ?
1. **0 min d'ETL & holdout compatible :** `ercot` est déjà préchargée sur le cluster ClickHouse pour le Track 3. Aucune donnée réseau européenne n'est préchargée (`electricity_15min` est un ancien panel de 370 clients portugais 2011–2014 sans règle 4CP).
2. **Asymétrie tarifaire unique au monde :** seul ERCOT applique la règle 4CP (4 pics d'été fixent 12 mois de coûts de transport), rendant l'avantage des **21 quantiles vs la médiane** immédiat et vérifiable face aux vrais quarts d'heure officiels publiés par ERCOT.
3. **Extension business :** prouvé sur le Texas (marché mondial #1 des datacenters IA, où Crusoe, Lancium et Emerald AI pratiquent déjà la flexibilité charge), transposable ensuite aux mécanismes d'effacement/capacité européens (ex. RTE en France).

---

## 2. Économie Réelle & Chiffres Vérifiés (Anti-Erreur Jury)

> **Règle d'or crédibilité (ingénieurs Mistral/infra) :** ne jamais annoncer *« 4 000 GPU = 100 MW = 8 M$ économisés »* (faux d'un facteur 15×). Utiliser uniquement les ordres de grandeur physiques et tarifaires sourcés ci-dessous et exposer tous les paramètres dans l'UI.

| Paramètre | Ordre de grandeur vérifié | Note / Source |
|---|---|---|
| **Puissance GPU** | ~1,3–1,5 kW/GPU tout compris (PUE + réseau) → **40 MW ≈ 28 000 GPU** · **100 MW ≈ 70 000 GPU** · **4 000 GPU ≈ 5–6 MW** | Physique standard clusters H100/B200 |
| **Tarif 4CP public (Oncor / CenterPoint)** | **~6,26 $/kW·mois** ≈ **70–75 k$/MW·an** (moyenne de la demande sur les 4 intervalles 15 min de juin–sept.) | Tarif Oncor Retail Delivery Service (p. 80), paramètre éditable dans l'UI |
| **Exposition annuelle 4CP** | **~2,8 M$/an** pour **40 MW flexibles** (~700 k$ par pic d'été) · **~7,0 M$/an** plafond brut pour 100 MW 100 % flexibles · **~700 k$/an** pour 10 MW flexibles (~175 k$/pic) | Toujours afficher le **gain net** = économies 4CP − coût d'opportunité de **toutes** les heures effacées |
| **Granularité officielle vs dataset** | ERCOT facture le **quart d'heure (15 min)** de pic ; `ercot` est **horaire (1 h)** | Déclarer explicitement ce proxy : un plan compte « couvert » si sa fenêtre d'effacement englobe l'intervalle officiel de 15 min |

---

## 3. Règle Mathématique 21 Quantiles (Pourquoi la Médiane Échoue)

### Piège mathématique à éviter absolument
- **Ne PAS sommer les `q90` des 8 zones** (la somme de 8 quantiles 0,90 surestime le `q90` système du Texas).
- **Méthode exacte :** agréger d'abord la charge totale ERCOT en ClickHouse SQL (`ercot_system_load = SUM(load)` sur les 8 zones), puis appeler **Timestral depuis SQL directement sur cette série système** (tout en gardant les 8 zones pour la décomposition / le multivarié).

### Politique décisionnelle fondée sur les coûts (vs `q50` et baseline)
Au lieu d'un seuil magique arbitraire, on extrait la probabilité de dépasser le record mensuel connu à l'instant $t$ depuis la distribution des **21 quantiles Timestral** (`0.01 → 0.99`) :

$$P\big(\text{Load}_{t+h} > \text{running\_max}_{\text{mois}}(t)\big) > c^* = \frac{C_{\text{effacement}}(W)}{C_{\text{pic raté}}}$$

- **Comparaison obligatoire à budget mensuel d'heures d'effacement identique** entre :
  1. **Baseline saisonnière dure :** créneau horaire historique / J−7 à même budget d'heures.
  2. **Timestral Médiane (`q50`) :** ne déclenche que lorsque la médiane dépasse le record → renvoie HTTP `200 OK` mais rate les pics chauds en queue haute (*Slide 13* en direct !).
  3. **Timestral Quantiles (`q90` & règle coût $c^*$) :** capture les pics tout en comptabilisant le coût exact des fausses alertes.

### Prescription exacte (format attendu par le jury — Slides p. 21 & 28)
> *« Demain 15h00–18h00 (CST), Timestral prévoit une pointe ERCOT à **72,4 GW (`q50`)** avec **`q10 = 69,1 GW`** et **`q90 = 76,2 GW`**, donnant **41 % de probabilité** de dépasser le record provisoire du mois (**73,8 GW**) — au-dessus du seuil coût **c\* = 30 %**. **VETO Critic appliqué** sur le job d'inférence `prod-api-tier0` (SLA strict, 15 MW maintenus). **Plan révisé (sandbox HITL) :** effacer **25 MW** de jobs batch checkpointés (`train-llm-v4`, `eval-sweep-12`) pendant 3 h → espérance nette **+195 k$** (vs 0 $ et risque −437 k$ à la médiane). Validation opérateur requise. »*

---

## 4. Architecture 5 Agents Anti-Slop (Slides p. 7, 13 & 17)

```mermaid
flowchart TD
    T["Trigger / Question opérateur<br/>(ex. Budget restant = 2 fenêtres ce mois-ci)"] --> O["1. Orchestrateur — Mistral Large 4<br/>Planifie, choisit série/horizon par tool call, arbitre"]
    O --> D["2. Data Agent — Ministral / Mistral Small<br/>ClickHouse SQL lecture seule : agrégat 8 zones, fraîcheur, running max"]
    O --> F["3. Forecast Agent — Timestral-209M via ClickHouse SQL<br/>21 quantiles + score anomalie Timestral + INSERT forecasts"]
    D --> C
    F --> C["4. Critic — 100 % Code Déterministe (VETO)<br/>Check fraîcheur, anomalie Timestral, budget d'heures, checkpointing & SLA<br/>Renvoie GO / VETO (constraints_pass = 0) / ABSTAIN"]
    C -- "VETO sur job protégé (200 OK → corrigé)" --> O
    C -- "Plan sûr (constraints_pass = 1)" --> R["5. Drafter — Ministral / Large 4<br/>Briefing q10/q50/q90 + coût faux positif + plan révisé"]
    R --> H{"Human-in-the-Loop (HITL)<br/>Clic opérateur obligatoire"}
    H -- "Approuver / Réduire / Refuser" --> S["Action Sandbox + ClickHouse agent_outputs"]
    S -. "run_id + langfuse_trace_id" .-> L["Langfuse<br/>Traces SQL/tools + Évals code + Score ANNOTATION + Coût/run"]
```

### Points clés anti-disqualification
- **Mistral Large 4 décide quoi prévoir (Règle 1) :** il invoque explicitement les outils `query_ercot_state` et `run_timestral_forecast(series, as_of, horizon)` — jamais de boucle Python codée en dur en amont.
- **Toutes les anomalies viennent de Timestral (Pack p. 2 & Slides p. 22) :** utiliser le dépassement de quantiles / la fonction anomalie Timestral, **aucun z-score SQL maison**.
- **Critic 100 % code qui bloque VRAIMENT (réponse directe Slides 13 & 17) :**
  - Table `gpu_jobs_sandbox` **explicitement déclarée synthétique** contenant un job batch avec checkpoint frais (`checkpoint_age_min <= 15`, `sla_tier = 'batch'`) et un job critique (`sla_tier = 'strict_realtime'`).
  - En démo live, le 1er brouillon tente d'effacer la capacité totale → HTTP `200 OK` → le Critic code renvoie **`constraints_pass = 0` (VETO)** → Large 4 révise en ne coupant que les jobs checkpointés → **`constraints_pass = 1`** → bouton HITL.
  - **Zéro LLM-as-a-judge** (respect strict du meme *Hallucination-as-a-Service*, Slide 17).

---

## 5. ClickHouse at Scale (15/15 pts) & Schéma SQL

### Pièges vérifiés avant d'écrire une ligne de SQL
1. **Starter kit `clickhouse-timeseries-ai` :** démarre sur **TimesFM (9q)** par défaut → **imposer `TIMESERIES_MODEL=timestral-209m`** (21 quantiles). Vérifier si l'UDF `aiForecast` tourne sur le cluster partagé ou via Docker Compose local branché sur les données du cluster.
2. **Holdout caché (Règle 4) :** vérifier `SELECT max(timestamp) FROM ercot` sur le cluster partagé. **Ne JAMAIS compléter la table depuis HuggingFace** (la queue manquante peut être le holdout du jury).
3. **Zéro faux join Track 3 :** ne **jamais** joindre `solar_1h` (2006), `wind_farms_hourly` (2019–2020) ou `electricity_15min` (Portugal 2011–2014). Si `weatherbench_hourly` couvre bien le Texas sur les années ≤ 2018, l'ajouter uniquement en covariable passée (ou ablation explicite déclarée) pour coller à la lettre à la spec Track 3 (*« using weather and schedules »*).

### Tables ClickHouse à créer (Règle 2 — tout atterrit dans ClickHouse)

```sql
-- 1. Vue agrégée système ERCOT (somme des 8 zones, ZÉRO fuite temporelle)
CREATE VIEW IF NOT EXISTS ercot_system_hourly AS
SELECT
    timestamp,
    sum(target) AS system_mw,
    count()     AS zones_present
FROM ercot
GROUP BY timestamp
HAVING zones_present = 8
ORDER BY timestamp;

-- 2. Table des vrais quarts d'heure officiels 4CP ERCOT (12–16 lignes sourcées)
CREATE TABLE IF NOT EXISTS ercot_official_4cp (
    year            UInt16,
    month           UInt8,
    interval_end_ct DateTime,
    official_mw     Float64,
    source_doc      String
) ENGINE = MergeTree()
ORDER BY (year, month);

-- 3. Stockage OBLIGATOIRE de chaque forecast Timestral (Règle 2 + AGENTS.md)
CREATE TABLE IF NOT EXISTS forecasts (
    run_id              String,
    langfuse_trace_id   String,
    forecast_created_at DateTime64(3) DEFAULT now64(3),
    model_name          LowCardinality(String),   -- 'timestral'
    model_size          LowCardinality(String),   -- '209m'
    series_id           LowCardinality(String),   -- 'ERCOT_SYSTEM' ou zone
    forecast_origin     DateTime,                 -- coupure AS_OF stricte
    target_timestamp    DateTime,
    horizon_step        UInt16,
    q01 Float64, q05 Float64, q10 Float64, q50 Float64, q90 Float64, q95 Float64, q99 Float64,
    quantiles_21        Array(Float64)
) ENGINE = MergeTree()
ORDER BY (series_id, forecast_origin, target_timestamp);

-- 4. Stockage OBLIGATOIRE de chaque sortie d'agent & décision HITL
CREATE TABLE IF NOT EXISTS agent_outputs (
    run_id            String,
    langfuse_trace_id String,
    created_at        DateTime64(3) DEFAULT now64(3),
    agent_role        LowCardinality(String),     -- orchestrator|data|forecast|critic|drafter|hitl
    model_name        LowCardinality(String),
    as_of_timestamp   DateTime,
    proposed_mw       Float64,
    window_start      DateTime,
    window_end        DateTime,
    critic_verdict    LowCardinality(String),     -- GO | VETO | ABSTAIN
    constraints_pass  UInt8,
    human_decision    LowCardinality(String),     -- PENDING | APPROVED | REDUCED | REJECTED
    cost_usd          Float64,
    payload_json      String
) ENGINE = MergeTree()
ORDER BY (created_at, run_id, agent_role);
```

### Comment maximiser les 15 pts `ClickHouse at scale` avec 8 zones (+ système = 9 séries)
- Exécuter un **backtest à origines glissantes** (chaque jour d'été juin–sept. à 06h00 sur 3 étés complets ex. 2018–2020 = ~366 origines × 9 séries × 48 h × 21 quantiles — ou élargi à 2010–2020 selon le benchmark de latence CPU à 12h45).
- Calculer **100 % en SQL** : `running_max` mensuel cumulatif strictement causal (`max(system_mw) OVER (... ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)`), pinball loss, couverture empirique `q10–q90`, et table comparative des politiques (`q50` vs `q90` vs `c*` vs `baseline J-7`).
- Afficher dans l'UI les métriques SQL réelles : **lignes lues, origines évaluées, forecasts stockés, latence SQL en ms**.

---

## 6. Protocole Backtest, Holdout Jury & Ratés Honnêtes (25/25 pts)

### Deux tableaux de résultats strictement séparés
1. **Qualité du forecast horaire (held-out strict, zéro donnée future) :**
   - Pinball loss (`q10`, `q50`, `q90`), MAE médiane, couverture empirique `q10–q90` (cible nominale 80 %).
   - Comparé à la baseline saisonnière **J−7 / même heure & jour de semaine**.
2. **Qualité de la décision 4CP (à budget d'heures mensuel égal) :**
   - **Pics officiels couverts / 12** (sur 3 étés, ex. 2018–2020), heures effacées, fausses alertes, coût des arrêts et **gain net simulé ($)**.
   - Comparaison côte à côte : `Baseline saisonnière` vs `Timestral q50` vs `Timestral q90 / c*`.

### Ratés honnêtes à montrer volontairement au jury (*« honesty about the misses »*)
- **1er septembre 2020 (pic officiel 4CP terminé à 14h30 CT, PUCT Revised Report p. 11) :** toute règle naïve « couper 16h–19h » le rate complètement ; même un modèle probabiliste peut manquer un pic avancé en début d'après-midi.
- **Tempête hivernale Uri (février 2021) :** la charge mesurée ERCOT est **censurée par les délestages forcés** (la vraie demande non servie dépassait la courbe enregistrée).
- **Proxy 1 h vs 15 min :** la table `ercot` étant horaire, les pointes infra-horaires rapides créent un bruit résiduel assumé.

### Commande prête pour le holdout caché du jury (Règle 4)
Prévoir une commande unique reproductible en < 3 minutes :
```bash
python -m src.run_holdout --as-of "2021-07-15T06:00:00" --horizon 48 --series ERCOT_SYSTEM
```
Elle lit la coupure demandée par le jury, lance le graphe 5 agents complet, écrit dans ClickHouse (`forecasts` + `agent_outputs`) et affiche le `langfuse_trace_id` direct.

---

## 7. Observabilité & Évals Langfuse (20/20 pts)

- **1 trace unique de bout en bout** regroupant : plan Large 4 → span SQL Data Agent → span SQL + Timestral Forecast Agent → span Critic Code → révision éventuelle → décision HITL.
- **3 évaluateurs 100 % code déterministes (zéro LLM-juge) :**
  1. `missed_4cp_green_trace` *(Slide 13)* : score `0` sur toute trace `200 OK` où la politique médiane (`q50`) n'a pas couvert un vrai pic 4CP alors que le signal existait en queue haute.
  2. `constraints_pass` *(Slide 17)* : score `0` sur le 1er brouillon qui viole le SLA/checkpointing, puis `1` après révision validée par le Critic.
  3. `net_value_and_cost` : coût LLM/tool exact du run (en centimes) + gain net simulé ($).
- **Score humain `ANNOTATION` :** le clic sur le bouton HITL dans l'UI pousse un vrai score d'annotation Langfuse sur ce `trace_id`.
- **Check accès jury (CRITIQUE) :** un projet Langfuse Cloud est privé par défaut → demander aux mentors dès 12h30 l'email/mode de partage pour que le lien soumis s'ouvre sans erreur 403.

---

## 8. Script Démo 3 Minutes en 5 Étapes (Slides p. 28)

> Les slides live p. 28 indiquent **3 minutes** (p. 29 et pack p. 5 indiquent **5 minutes**). Caler la démo + vidéo sur **3 min 00 chrono** pour laisser 2 min de Q&A en salle.

| Chrono | Étape officielle (Slide 28) | Ce qu'on montre à l'écran |
|---|---|---|
| **0:00–0:20** | **1. Trigger** | Question opérateur réaliste : *« Il nous reste 2 fenêtres d'effacement ce mois-ci sur notre tranche flexible de 40 MW (~28 k GPU). Faut-il couper demain ? »* + date `AS_OF` visible. |
| **0:20–0:40** | **2. Plan multi-agents** | Mistral Large 4 orchestre et délègue par tool calls à `Data` → `Forecast` → `Critic (code)` → `Drafter`. |
| **0:40–1:20** | **3. SQL + Timestral** | Requête ClickHouse agrégeant les 8 zones + appel `aiForecast` (`timestral-209m`, 21 quantiles) + comparaison directe du backtest gelé (`q90 / c*` vs `q50` vs baseline J−7 à budget égal). |
| **1:20–2:20** | **4. Décision + Veto + HITL** | Affichage fenêtre, MW, `q10/q50/q90` et coût d'une fausse alerte. Le Critic **bloque en live** le job sous SLA (`constraints_pass = 0`), présente le plan sûr réduit (`25 MW` checkpointés), et l'opérateur clique **Approuver en sandbox**. |
| **2:20–3:00** | **5. Trace Langfuse** | Ouverture de **ce même `trace_id`** dans Langfuse : spans SQL, veto scoré, éval `missed_4cp_green_trace` (`200 OK` mais faux à la médiane), annotation humaine, latence et coût/run. Conclusion sur un raté honnête (ex. 1er sept. 2020 à 14h30). |

---

## 9. Plan de Guerre & Répartition Équipe (12h15 → 15h45)

> **Conflit horaire officiel :** Slides live p. 4 & 29 = **hard stop 16h00** vs Resource Pack = **17h00**. **Soumettre impérativement à 15h45** (repo + vidéo 3 min + lien Langfuse vérifié ouvert).

### Checklist 10 minutes (12h15 → 12h25)
- [ ] **Inscrire l'équipe** (nom + membres) avant **12h30** pour obtenir le numéro de salle.
- [ ] Confirmer auprès d'un mentor : hard stop **16h00 vs 17h00** + comment partager le projet **Langfuse** aux juges.
- [ ] Lancer `SELECT count(), min(timestamp), max(timestamp) FROM ercot` sur le cluster partagé (+ vérifier si `weatherbench_hourly` couvre le Texas).
- [ ] Tester 1 appel `aiForecast(..., 48)` avec `TIMESERIES_MODEL=timestral-209m` (vérifier 21 quantiles + chronométrer la latence CPU).

### Répartition des rôles (4–5 personnes)

| Rôle | Propriétaire | Livrable vérifiable à 14h30 | Points sécurisés |
|---|---|---|---|
| **P1 · ClickHouse & Labels** | 1 pers. | Vues `ercot_system_hourly`, table `ercot_official_4cp`, tables `forecasts` & `agent_outputs`, SQL running max & pinball | **15/15** ClickHouse at scale |
| **P2 · Timestral & Backtest** | 1 pers. | Connexion `timestral-209m` (21q), backtest glissant 3 étés vs `q50` vs baseline J−7 à budget égal, CLI `run_holdout` | **25/25** Forecast & prescription |
| **P3 · 5 Agents & Critic Code** | 1 pers. | Orchestrateur `mistral-large-4`, sub-agents `ministral`, Critic 100 % code (VETO SLA/checkpoint + anomalie Timestral), HITL | **25/25** Multi-agent design |
| **P4 · Langfuse & Évals** | 1 pers. | Tracing complet (`langfuse_trace_id` ↔ ClickHouse), 3 évals code (`missed_4cp_green_trace`, `constraints_pass`, coût/run), `ANNOTATION` HITL | **20/20** Observability & eval |
| **P5 · UI Brute, Vidéo & Submit** *(ou fusion P4 si 4)* | 1 pers. | UI sobre (courbe `q10–q90`, paramètres tarif/coût éditables, bouton HITL), README Règle 6, vidéo 3 min (5 étapes), soumission 15h45 | **15/15** Decision & impact |

### Jalons horaires
- **12h25 :** Équipe inscrite + 1er appel SQL `timestral-209m` réussi + latence mesurée.
- **13h15 :** Tranche verticale 1 origine complète (`SQL → 21q → Large 4 → Critic VETO → ClickHouse → Langfuse`).
- **14h30 :** Backtest 3 étés + comparatif baselines + commande `holdout` + UI + évals code figés.
- **15h10 :** Gel du code, écriture README (Règle 6 transparence), enregistrement vidéo 3 min.
- **15h45 :** Vérification des 3 liens (repo, vidéo, Langfuse ouvrable) et **soumission finale**.

---

## 10. Sources Primaires Vérifiées

- **ERCOT 4CP Archives officielles :** https://www.ercot.com/mktinfo/data_agg/4cp
- **PUCT — Revised 2020 4CP Report (pic du 1er sept. 2020 terminé à 14h30, p. 11) :** https://interchange.puc.texas.gov/Documents/51612_55_1120963.PDF
- **Oncor Electric Delivery — Tariff for Retail Delivery Service (règle 4CP, p. 80) :** https://www.oncor.com/content/dam/oncorwww/documents/about-us/regulatory/tariff-and-rate-schedules/Tariff%20for%20Retail%20Delivery%20Service.pdf.coredownload.pdf
- **ClickHouse × Timestral starter (`TIMESERIES_MODEL=timestral-209m`) :** https://github.com/ClickHouse/clickhouse-timeseries-ai
- **Mistral AI — Timestral (21 quantiles, 209M, 15 oct. 2026) :** https://github.com/mistralai/timestral · https://mistral.ai/news/timestral/
- **Chronos datasets (origine officielle de la table `ercot`, annexe B.1) :** https://arxiv.org/pdf/2403.07815
