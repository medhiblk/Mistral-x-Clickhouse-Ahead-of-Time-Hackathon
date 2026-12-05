# COUPE LES GPU : recherche sourcée sur le 4CP ERCOT, l'effacement GPU et l'UI opérateur

> Produit par un workflow de recherche le 05/12/2026 : 23 sources, 100 affirmations extraites, 25 vérifiées par 3 vérificateurs chacune, 23 confirmées, 2 réfutées.
> **Règle d'usage :** un chiffre absent de ce fichier n'est pas vérifié. Dans l'UI, il doit apparaître comme un paramètre ou une hypothèse, pas comme un fait.

---

## 1. Mécanique 4CP : faits vérifiés

### 1.1 Intervalles officiels 4CP 2024 (source primaire, vote 3-0)
Source : dépôt ERCOT auprès de la PUCT, Docket 55999, item 84 (26/11/2024), sous 16 TAC §25.192(d) et les Protocoles ERCOT §9.17.1.
https://interchange.puc.texas.gov/Documents/55999_84_1445376.PDF

| Mois | Intervalle 15 min (CT) | Charge CP (MW) |
|---|---|---|
| Juin | **30/06/2024 17:45 (dimanche)** | 79 749,85 |
| Juillet | 01/07/2024 17:00 | 81 184,39 |
| Août | 20/08/2024 17:00 | 85 357,56 |
| Septembre | 20/09/2024 16:00 | 77 878,82 |
| **Moyenne 4CP** | | **81 042,66** |

- La charge CP exclut les exports DC tie, les exports Block Load Transfer et la **wholesale storage load (WSL)**.
- Le dépôt **ne précise pas** si l'horodatage marque le début ou la fin de l'intervalle. La convention de règlement ERCOT est probablement « interval-ending » (17:45 = 17:30–17:45 CT). À afficher comme hypothèse.
- Les totaux sont des sommes de charges DSP ; ils diffèrent du record « system peak » d'ERCOT (environ 85,5 GW le 20/08/2024).

### 1.2 Le proxy horaire ou opérationnel n'est pas le 4CP (vote 3-0)
Sources : Grid Status (https://blog.gridstatus.io/ercot-4cp-2025-june/), corroboré par le Market Notice ERCOT M-B080124-01.
- L'intervalle n'est fixé **qu'après la fin du mois**, à partir des données de règlement.
- De 2016 à 2023, **78 %** des intervalles CP coïncidaient avec le pic de charge opérationnelle.
- En **juin 2024**, l'intervalle officiel n'était que **33e** en charge temps réel. Beaucoup de participants ont visé le 27/06 à 17:00, quand la recharge du stockage dépassait 500 MW, contre 63 MW le 30/06.
- En 2024, le maximum horaire tombait en HE18 alors que l'officiel de juillet et d'août est à 17:00. En septembre, le maximum horaire tombait le 19/09 (HE17), l'officiel le 20/09 à 16:00.
- Nuance : en juillet et en septembre 2024, l'intervalle officiel restait 3e en charge opérationnelle. Il faut dire « pas garanti », pas « jamais ».

### 1.3 Été 2025 et charge censurée (Board ERCOT, vote 3-0)
Source : https://www.ercot.com/files/docs/2025/09/15/12-Summer-2025-Operational-and-Market-Review.pdf
- Pic : **83 878 MW le 18/08/2025, HE17**.
- Réduction estimée par ERCOT : environ **3 151 MW** pour le minage crypto et environ **1 501 MW** pour l'évitement 4CP. Le pic aurait atteint environ **88 530 MW**, soit environ 4,65 GW et environ 5 % de plus.
- Ce sont des estimations contrefactuelles, horaires et additionnées, pas des mesures de compteur.
- Intervalles 4CP 2025 (Energy Edge, source secondaire, confiance moyenne) : 19/06 17:00, 30/07 17:00, 18/08 17:00 (83,97 GW sur 15 min), 04/09 17:30.

### 1.4 Les grandes charges s'effacent déjà seules (ERCOT, mai 2024, vote 3-0)
Source : https://www.ercot.com/files/docs/2024/05/05/Large%20Loads%20and%20Ancillary%20Services.pdf
- **Plus de 2 GW** de grandes charges (surtout du minage crypto) s'effacent d'elles-mêmes, sans dispatch, pendant les prix élevés, le 4CP et la météo extrême. La charge nette devient plus variable et l'erreur de prévision augmente, ce qui a pu déclencher manuellement de l'ECRS qui n'aurait pas été nécessaire.
- Constat antérieur à RTC+B (déc. 2025), aux règles LFL/CLR et à SB 6 : à étiqueter « ERCOT, mai 2024 ».

### 1.5 ⚠ Risque réglementaire majeur : PUCT Project 58000 (vote 3-0)
Source : https://www.ercot.com/files/docs/2026/07/23/PUCT-Project-58000-pfp_adopted-9-July-2026.pdf
- Proposition de passer du **4CP à un 12CP mesuré sur 30 min**. Le 12CP retiendrait les 12 pics mensuels d'octobre à septembre. Les fenêtres de 30 min commenceraient à chaque quart d'heure, la WSL serait **incluse**, et la première année de mesure irait du **01/10/2026 au 30/09/2027**.
- **Demande facturable minimale** pour les grandes charges (§25.194) : le plus élevé de trois montants, à savoir la demande contractuelle, le NCP le plus haut de l'année passée ou la demande 12CP. La facturation commencerait dès que la capacité est disponible, sur une durée proposée de 20 ans. Pour un datacenter concerné, **effacer aux pics ne réduirait presque plus la charge de transport**.
- Statut au 05/12/2026 : c'est une **proposition**. Le redline du staff date du 24/11/2026 et la réunion du 03/12/2026 a eu lieu, mais aucun ordre d'adoption n'a été confirmé. L'échéance SB 6 est le 31/12/2026.
- Le seuil du §25.194 n'a pas été vérifié. Un site de 100 MW est probablement concerné ; pour un site de 40 MW, c'est incertain.
- **Conséquence produit :** le moteur doit être indépendant du régime. Le nombre de pics, la durée d'intervalle et la règle de facturation sont des paramètres, et un bandeau « RÉGIME » reste affiché en permanence.

### 1.6 Économie (formule seulement, aucun tarif TDSP vérifié)
```
économie_annuelle ≈ tarif_transport_$/kW·mois × 12 × kW_évités_moyens_sur_intervalles_CP
```
Les tarifs Oncor, CenterPoint, AEP Texas et TNMP **n'ont pas été vérifiés**. Il faut les saisir comme paramètre « Tarif $/kW·mois (hypothèse) ». Aucune comparaison de facture 40 MW vs 100 MW n'est sourcée.

### 1.7 Acteurs et cadre de l'effacement flexible
- **Emerald AI** (dépôt à la task force LFL d'ERCOT, 28/03/2025) : les charges réactives aux prix ont un bilan mitigé. Le réseau veut une réponse **déterministe, tenue sur une durée définie et auditable**.
- **SB 6 §39.170** (texte adopté) : délestage des nouvelles grandes charges lors d'un firm load shed, et service d'urgence de réduction de demande attribué par mise en concurrence, réservé aux charges de **75 MW ou plus** et excluant celles qui s'effacent sur signal prix. Un site de 100 MW y serait éligible, pas un site de 40 MW.
- **Essai Emerald AI × Oracle à Phoenix** (mai 2025, prépublication arXiv du fournisseur, confiance moyenne) : un cluster de 256 A100 réduit sa puissance de **25 % pendant 3 h**, avec des rampes de 15 min et zéro violation de SLA déclarée. Les paliers :
  - **Flex 0** : aucune réduction (inférence temps réel, serving) ; **jamais touché**.
  - **Flex 1** : jusqu'à −10 % de débit.
  - **Flex 2** : jusqu'à −25 %.
  - **Flex 3** : jusqu'à −50 %.

  https://arxiv.org/html/2507.00909v1
- Les pratiques de Crusoe, de Lancium et du programme ERS **n'ont pas été vérifiées**.

---

## 2. Pièges de données (vérifiés)

- **EIA-930 (ERCO)** : moyennes horaires horodatées en **heure de fin** (la ligne de 01:00 couvre 00:00–01:00), publiées dans le fuseau local de la BA. Les jours de changement d'heure comptent 23 h ou 25 h, avec doublons ou trous. Des champs UTC existent. https://www.eia.gov/electricity/930-content/about.html
- ❌ RÉFUTÉ (0-3) : « les données horaires par BA sont publiées sans aucune imputation ». Ne pas l'afficher.
- **Dataset Chronos `ercot` (2004–2021)** : **il ne recouvre pas** les intervalles officiels 2024–2025 vérifiés ici. Le backtest principal se fait donc sur 2018–2021, avec les labels de `data/ercot_official_4cp.csv`. Pour 2024, il faut la table `ercot_observation_revisions` (EIA-930, voir §7).
- **Non vérifiés par cette recherche** : la censure de la charge pendant Uri et la méthode anti-fuite pour HRRR. Le **01/09/2020 à 14:30 CT** figure dans `data/ercot_official_4cp.csv` avec la source `PUCT_51612_Revised_2020_4CP` (64 829 MW), mais il n'a pas été recoupé ici (voir §7). Le **20/09/2024 à 16:00** est un exemple confirmé d'un pic hors de la fenêtre 17h–19h.

---

## 3. Opérations GPU et décision

- **Paliers Flex 0–3** : voir §1.7. Ils fondent directement les statuts SAFE/BLOCKED du registre des jobs.
- **Temps de checkpoint, drain et redémarrage H100/B200, coût en $/GPU-h ou $/MWh effacé** : **non vérifiés**. À exposer comme paramètres (`C_eff`, `max_ckpt_age_min`).
- **Fatigue d'alerte (EEMUA 191 / ASM, 2005, confiance moyenne)** : la cible est de moins d'1 alarme par 10 min et par opérateur, 1 à 2 étant « gérable » ; après un incident, au plus 10 alarmes dans les 10 premières minutes. Sur 37 consoles, 95 % avaient des pics de 31–50 alarmes par 10 min. Pour un outil 4CP, l'équivalent est un **budget mensuel d'alertes et d'heures d'effacement**. C'est ce budget qui justifie la règle coût/probabilité plutôt qu'un seuil sur q50.
- **Règle de décision** `P(Load > running_max) > C_eff / C_pic` : c'est le modèle coût-perte classique ; il n'a **pas été sourcé** dans ce cycle. Sa justification vient du compromis budget/fatigue ci-dessus.
- **Précédent HITL chez Google SRE (AI Operator)** : l'échelle d'autonomie va de L0 à L4. En **L2, un humain approuve explicitement tout plan avant actuation**, et les opérations critiques tournent aujourd'hui en L2. Un contrôle pré-vol **rétrograde automatiquement de L3 à L2** si le risque est élevé ; l'exemple de Google est le drain d'une cellule pendant un pic régional. Autres garde-fous : `dry_run=true`, circuit breakers, et un **« Red Button »** qui met tout en pause. https://sre.google/resources/practices-and-processes/ai-engineering-reliable-operations/

---

## 4. Les 7 pièges terrain (« honest misses ») à afficher dans l'UI

1. **Faux pic de juin 2024** : le pic opérationnel du 27/06 à 17:00 n'était pas le 4CP. L'officiel était le **30/06 à 17:45, un dimanche**, 33e en charge temps réel. Une règle « jours ouvrés » échoue.
2. **Proxy horaire vs 15 min** : maximum horaire en HE18 contre 17:00 officiel ; le 19/09 contre le **20/09 à 16:00** en septembre.
3. **Convention d'horodatage** : début ou fin d'intervalle non précisé dans le dépôt, heure de fin dans l'EIA-930, changement d'heure CT/CDT (23 h ou 25 h).
4. **Charge censurée** : environ 4,65 GW d'effacement au pic de 2025 (estimation ERCOT). L'historique sous-estime la demande sous-jacente.
5. **Charge CP ≠ charge opérationnelle** : WSL, DC ties et finalisation après la fin du mois.
6. **Les autres s'effacent aussi** : plus de 2 GW d'effacement spontané déplacent le pic et accroissent l'erreur.
7. **Régime réglementaire mouvant** : 12CP sur 30 min et demande facturable minimale pourraient ôter toute valeur à l'évitement 4CP pour un grand datacenter.

---

## 5. Wireframe fonctionnel (proposition de design, non validée par des opérateurs)

```
┌───────────────────────────────────────────────────────────────────────────────────────┐
│ AS_OF 2024-08-18 17:00 CT (interval-ending) │ HORIZON 48 h │ RÉGIME 4CP §25.192 ⚠ 12CP/30min proposé (P.58000) │
│ run_id … │ Trace Langfuse ↗ │ coût run $0.0x │ latence x s                                │
├──────────────────────────────────────────────────────┬────────────────────────────────┤
│ PRÉVISION CHARGE ERCOT, 48 h, pas de 15 min          │ DÉCISION                       │
│  bande grise q10–q90, ligne q50, observé (backtest)   │ P(Load > running_max) = 0.31   │
│  ── running_max mensuel (charge CP)                  │ seuil C_eff/C_pic      = 0.12  │
│  ▒▒ fenêtre d'effacement proposée                    │ ► GO │ VETO │ ABSTAIN │ HITL ✔ │
│  (couleur réservée à l'anormal, ISA-101)              │ 25 MW · 16:30–18:00 CT         │
│                                                      │ Δ$ attendu [q10 … q90]          │
├──────────────────────────────────────────────────────┴────────────────────────────────┤
│ REGISTRE DES JOBS GPU                                                                  │
│ job │ Flex │ MW │ âge ckpt │ drain │ statut │ raison                                   │
│ inf-api-prod │ 0 │ 6 │ – │ – │ BLOCKED │ Flex 0 : SLA strict                           │
│ pretrain-7b │ 3 │ 14 │ 9 min │ 4 min │ SAFE │                                          │
│ eval-sweep │ 2 │ 11 │ 41 min │ 2 min │ BLOCKED │ ckpt > 30 min                         │
├───────────────────────────────────────────┬───────────────────────────────────────────┤
│ CRITIC (déterministe)                     │ BACKTEST 2024 (touchés / ratés)           │
│ ✔ aucun Flex 0 dans le plan               │ juin ✗ 30/06 17:45 dimanche (33e en RT)   │
│ ✗ âge ckpt ≤ 30 min → VETO eval-sweep     │ juil ✔ │ août ✔ │ sept ✗ 20/09 16:00      │
│ ✔ budget heures restant 7,5/12            │                                           │
│ ✔ données fraîches (< 1 h)                │                                           │
│ [SQL ClickHouse exact ▾]                  │                                           │
├───────────────────────────────────────────┴───────────────────────────────────────────┤
│ CONTRÔLES : tarif $/kW·mois (hyp.) │ C_eff $/MWh (hyp.) │ budget h │ AS_OF │ régime 4CP/12CP │
│ [ Approuver (sandbox) : saisir « 25 MW » ]                        [ ■ RED BUTTON – PAUSE ] │
└───────────────────────────────────────────────────────────────────────────────────────┘
```

**États**
- **GO** : plan proposé, en attente de signature. Aucune action.
- **VETO** : une règle déterministe échoue (job Flex 0 dans le plan, checkpoint trop vieux, budget d'heures épuisé, données périmées).
- **ABSTAIN** : P sous le seuil, ou incertitude ou données insuffisantes. La décision est journalisée.
- **HITL APPROVED** : signature humaine, exécution en sandbox, ligne ClickHouse avec `langfuse_trace_id`.

**Démo en 5 étapes (3 min)**
1. Fixer AS_OF 48 h avant le 20/08/2024 : montrer la bande q10–q90 et le running_max.
2. q50 reste « vert » sous running_max, mais P(dépassement) dépasse le seuil : **GO 25 MW**.
3. Le Critic oppose un **VETO** (Flex 0 ou checkpoint trop âgé), le Drafter révise, la proposition repasse en GO.
4. **HITL APPROVED** : afficher la ligne ClickHouse, la trace Langfuse et le coût du run.
5. Panneau backtest 2024 avec les ratés (30/06 dimanche, 20/09 16:00) et le bandeau 12CP.

---

## 6. Questions ouvertes (à combler avant la démo)
- Adoption du projet PUCT 58000 (03/12 ou avant le 31/12/2026) ; seuil du §25.194 (40 MW ?).
- Tarifs de transport 2025–2026 d'Oncor, CenterPoint, AEP Texas et TNMP.
- Intervalles 4CP officiels 2004–2021, pour aligner le backtest sur le dataset `ercot` ; réalité du 01/09/2020 à 14h30 ; traitement d'Uri.
- Temps de checkpoint, drain et redémarrage H100/B200 ; coût en $/GPU-h.

## Réfuté (ne pas afficher)
- « Emerald : les hyperscalers accepteraient 25 % pendant 200 h contre une interconnexion prioritaire de 1 GW » (1-2).
- « EIA-930 par BA sans aucune imputation » (0-3).

---

## 7. Recoupement avec le repo (05/12, à lire par tous les agents)

Ce qui suit confronte la recherche ci-dessus au contenu du repo : `data/`, `src/contracts.py`, `data/backtest_results_2018_2020.json` et `AGENTS.md`.

### 7.1 Chiffres du repo que cette recherche N'A PAS vérifiés : à étiqueter « hypothèse » dans l'UI et le pitch
| Où | Valeur | Statut |
|---|---|---|
| `src/contracts.py`, `AGENTS.md` §3.7 | Oncor 4CP `70 000 $/MW·an` (« ~6,26 $/kW·mois ») | **Non vérifié.** Incohérence interne : 6,26 × 12 × 1 000 = **75 120 $/MW·an**, alors que 70 000 $/MW·an = **5,83 $/kW·mois**. Choisir l'un ou l'autre et citer le tarif Oncor en vigueur. |
| `src/contracts.py` | `curtailment_cost_usd_per_mwh = 250` | Hypothèse de calcul : aucun coût d'opportunité GPU en $/GPU-h n'a été sourcé. |
| `AGENTS.md` §3.7 | « 40 MW ≈ 28 000 GPU », « 100 MW ≈ 70 000 GPU » | Ordre de grandeur plausible (≈ 1,4 kW tout compris par GPU), non sourcé ici. |
| `data/ercot_official_4cp.csv` | 2018–2021, dont **01/09/2020 14:30 CT** (PUCT 51612) | Seul 2024 (`*_2024_verified.csv`, Docket 55999) a été recoupé avec la source primaire. Comme le demande `BACKTESTING.md` §4, rapprocher 2018–2021 de leurs dépôts PUCT avant tout chiffrage financier. |

### 7.2 Constats sur le backtest 2018–2020 (`data/backtest_results_2018_2020.json`)
- **Bande q10–q90 trop étroite** : couverture observée de **74,3 %** pour 80 % nominal ; q05–q95 à **85,4 %** pour 90 %. C'est un honest miss à afficher : les queues de Timestral sont **sous-dispersées** sur les heures de pointe. Cela justifie que le Critic exige une marge ou que la règle utilise un quantile supérieur.
- **2021 est bien gardé à l'écart** (`holdout_reserved: "2021 untouched"`). Les origines de l'été 2021 ne doivent pas avoir février 2021 (Uri, charge censurée) dans leur contexte. `src/timestral_engine.py` signale déjà un régime anormal ; vérifier la longueur de contexte effective.
- **Ratés documentés** : 2019-07 (pic à 16:00, q90 à 67,6 GW contre 70,9 GW réalisés) et 2019-09. Les afficher tels quels dans le panneau backtest.

### 7.3 Données 2024 (`ercot_observation_revisions`, EIA-930)
- Elles permettent la démo « AS_OF 48 h avant le 20/08/2024 ». Il s'agit de **moyennes horaires en heure de fin (EIA-930)**, et non de l'intervalle de règlement de 15 min. Les 85 379 MW EIA (horaire) et les 85 357,56 MW PUCT (15 min, charge CP sans WSL ni DC ties) sont deux métriques différentes : afficher les deux avec leur nom, sans prétendre qu'elles concordent.
- La démo 2024 n'est **pas** un holdout du jury : les données ont été ajoutées par l'équipe. Elle doit rester séparée du score de backtest 2018–2021.

### 7.4 Météo
- Le contenu exact de `weatherbench_hourly` (réanalyse observée ou prévisions émises) **n'a pas été vérifié**. WeatherBench repose en général sur ERA5 (réanalyse). Si c'est le cas, l'utiliser comme covariable *future* constitue une fuite. La consigne d'`AGENTS.md` §1 (covariable passée uniquement, ou ablation explicite) s'applique ; dans le cas d'une ablation, l'annoncer comme « météo parfaite ».

### 7.5 Pitch : régime réglementaire
- PUCT Project 58000 (12CP sur 30 min, demande facturable minimale des grandes charges) : **pas d'ordre d'adoption confirmé au 05/12/2026**. Formulation suggérée pour le jury : « le moteur est paramétré en N pics × durée d'intervalle ; le passage au 12CP change un paramètre, pas l'architecture ».
