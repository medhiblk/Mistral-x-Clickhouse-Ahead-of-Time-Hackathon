# COUPE LES GPU — architecture et utilisation de Timestral

L’application aide un exploitant de datacenter à décider quels calculs GPU flexibles décaler, et pendant quel créneau. Elle assemble quatre choses distinctes : **l’historique de charge**, **une prévision probabiliste**, **les contraintes des jobs** et **une décision humaine**. [Le problème métier et le pitch](COUPE_LES_GPU_FICHE_ORALE.md)

## Les mots à connaître

**4CP** signifie *Four Coincident Peaks*, ou « quatre pics coïncidents ». Dans le régime ERCOT historique, on retient **un seul quart d’heure par mois**, de juin à septembre : celui où la charge de l’ensemble du réseau ERCOT est la plus élevée pour ce mois. À chacun de ces quatre instants, on relève aussi la puissance moyenne appelée par le site. Pour un site dont le tarif est indexé sur le 4CP, la moyenne de ces quatre puissances sert de base à une partie de la facturation du transport. « Coïncident » veut dire que le compteur du site est lu au **même moment que le pic du réseau**, qui peut être différent du pic propre au site. [Calculs 4CP d’ERCOT](https://www.ercot.com/mktinfo/data_agg/4cp) · [Règle PUCT §25.192](https://ftp.puc.texas.gov/public/puct-info/agency/rulesnlaws/subrules/electric/25.192/25.192.pdf)

**Exemple.** Un site appelle **40 MW** à chacun des quatre pics. Sa moyenne 4CP est de **40 MW**. S’il réduit sa charge de **20 MW pendant tout le quart d’heure** de juillet, les quatre mesures deviennent 40, 20, 40 et 40 MW. La moyenne tombe à **35 MW**. Dans cet exemple simplifié, la base 4CP baisse donc de **5 MW**, à condition que l’intervalle de juillet reste le pic officiel.

| Terme | En clair |
| --- | --- |
| **ERCOT** | L’opérateur du réseau électrique qui dessert la majeure partie du Texas. Les pics 4CP sont définis à l’échelle de son réseau. |
| **MW / MWh** | Le MW mesure une puissance. Le MWh mesure une quantité d’énergie sur une durée. Réduire la puissance de 20 MW pendant 15 minutes réduit l’énergie consommée sur ce créneau de 5 MWh. |
| **Effacement** | Réduction temporaire de la puissance appelée. Ici, on simule le report de jobs GPU flexibles. |
| **Checkpoint / SLA** | Le checkpoint sauvegarde l’état d’un job pour qu’il puisse reprendre. Le SLA fixe des engagements de service, par exemple un délai de réponse à respecter. |
| **q50 / q90** | Deux quantiles de la prévision Timestral pour une heure donnée. q50 est la médiane. q90 est un niveau que la charge devrait rester en dessous d’environ 90 % du temps si le modèle est bien calibré. |
| **Backtest** | Replay du passé : on prend une décision avec les données admissibles à l’heure choisie, puis on vérifie si le créneau aurait couvert le pic officiel. |
| **HITL** | *Human in the loop*. L’opérateur approuve ou refuse la proposition en simulation. |
| **12CP** | Variante avec un pic par mois sur douze mois. Les règles de mesure et de facturation dépendent du régime applicable. |

## 1. Le trajet d’une décision

```mermaid
flowchart TD
    A["Exploitant ou replay : date de décision et budget"] --> B["Mistral Large 4 : plan et choix de série"]
    B --> C["ClickHouse : historique horaire ERCOT et seuil"]
    C --> D["Timestral-209M : quantiles de charge par heure"]
    D --> E["Python : heure candidate, risque et coût"]
    E --> F["Critic : SLA, checkpoint, puissance et budget"]
    F -->|VETO| G["Mistral : révise les jobs proposés"]
    G --> F
    F -->|GO| H["Opérateur : approuve ou refuse en simulation"]
    F -->|ABSTAIN| I["Aucun effacement recommandé"]
    D --> J["ClickHouse : prévisions par run"]
    F --> K["Langfuse : traces et scores"]
    H --> K
```

Le parcours fait **une révision du brouillon puis une nouvelle vérification**. Le schéma représente ce passage du VETO à la révision. La décision finale peut rester bloquée après le second contrôle.

| Où lire | Ce que le code fait |
| --- | --- |
| [`src/run_holdout.py`](../src/run_holdout.py), [`src/ui.py`](../src/ui.py), [`src/api.py`](../src/api.py) | Entrées CLI, cockpit Streamlit et API JSON. Le cutoff `as_of` est la date à laquelle l’opérateur est censé voir les données. |
| [`src/agents.py`](../src/agents.py) | Orchestre un run. Mistral Large 4 propose la série et l’horizon, puis révise la liste des jobs après le retour du Critic. Le rédacteur produit une explication à partir des chiffres calculés. |
| [`src/clickhouse_client.py`](../src/clickhouse_client.py) | Lit le contexte, agrège les huit zones pour `ERCOT_SYSTEM` et calcule le seuil. Sur la branche archive, le seuil est le maximum entre la charge déjà observée dans le mois et un repère fondé sur les années précédentes. |
| [`src/forecast.py`](../src/forecast.py), [`src/timestral_engine.py`](../src/timestral_engine.py) | Convertissent le contexte en prévision horaire, sélectionnent une heure candidate et calculent son risque de dépasser le seuil. |
| [`src/critic.py`](../src/critic.py), [`src/contracts.py`](../src/contracts.py) | Appliquent les contraintes déterministes et les hypothèses économiques. Un VETO ne peut pas être contourné par le texte du modèle. |
| [`sql/01_schema.sql`](../sql/01_schema.sql), [`src/observability.py`](../src/observability.py) | Stockent les prévisions et les sorties d’agents dans ClickHouse et relient les traces et les scores à un `run_id` et un `langfuse_trace_id`. |

## 2. Timestral, concrètement

**Entrée.** Une seule série de charge électrique horaire en MW, ordonnée dans le temps. Pour `ERCOT_SYSTEM`, on somme les huit zones **avant** l’inférence. Additionner les huit q90 ne donne généralement pas le q90 du réseau. L’adaptateur local exige au moins 24 points. Le client ClickHouse demande jusqu’à 720 heures de contexte par défaut.

**Sortie.** Le modèle préentraîné `mistralai/Timestral-209M` est appelé sans réentraînement dans le pipeline. Pour un horizon de **48 h**, il renvoie **48 × 21 = 1 008 valeurs de quantile**. Par heure, q50 est la médiane, q90 une estimation de la valeur sous laquelle la charge devrait se trouver 90 % du temps si le modèle est bien calibré, et q10–q90 une bande prédictive nominale à 80 %. La sortie complète est enregistrée dans `forecasts` avec le modèle, son origine et ses heures cibles. [Contrats et grille de quantiles](../src/contracts.py)

**Passage à la décision.** Le pipeline choisit l’heure au q90 le plus élevé parmi les 24 premières heures utiles. Il estime par interpolation des quantiles la probabilité de dépasser le seuil de charge **à cette heure**. Ce score ne donne directement ni la probabilité d’un excès à n’importe quel moment de la journée, ni la probabilité d’être le pic officiel définitif du mois. La politique de décision compare ce score à un seuil économique, avec un plancher de 25 % dans le pipeline actuel. Le Critic vérifie ensuite si le créneau et les jobs sont exploitables. [Sélection horaire](../src/forecast.py) · [Politique et contrôles](../src/agents.py)

| Mode | Où Timestral tourne | Ce que tu peux vérifier |
| --- | --- | --- |
| `clickhouse_sql:aiForecast` | ClickHouse appelle une UDF exécutable configurée avec Timestral-209M. `TIMESTRAL_SQL_UDF` permet de choisir son nom. | Le backend doit porter ce préfixe. L’adaptateur refuse une réponse à neuf quantiles, typique de TimesFM. |
| `local_timestral_209m:…` | Si l’appel SQL échoue, Python exécute les poids Timestral en local sur l’historique extrait de ClickHouse SQL et réinsère les quantiles dans ClickHouse. | Le backend indique CPU ou CUDA et la latence d’inférence. Le paquet Timestral, PyTorch et les poids préalablement mis en cache sont requis. Le fallback utilise `local_files_only=True`. C’est le mode du backtest réel enregistré. |
| `dry_run_fixture` | Le pipeline utilise une série et des quantiles de test. | Ce mode valide le parcours et les garde-fous sans identifiants. Ses chiffres ne mesurent pas la précision de Timestral. |

Dire au jury **« ClickHouse fournit l’historique et stocke les résultats. Le backtest publié a exécuté Timestral-209M en Python »**. L’intégration UDF est disponible dans le code pour un environnement qui l’héberge. [Provenance du run](../README.md#quickstart) · [Modèle](https://huggingface.co/mistralai/Timestral-209M)

## 3. Comment le vérifier soi-même

Depuis la racine du dépôt, avec Python 3.12 :

```bash
python -m src.run_holdout --as-of 2020-08-12T06:00:00 --horizon 48 --dry-run
```

Lis `forecast_backend`, `peak_forecast`, `initial_critic`, `final_critic` et `human_decision`. Le run de vérification donne `dry_run_fixture`, puis **VETO** sur le brouillon, **GO** après révision (**25 MW** admissibles dans le scénario) et **PENDING** côté humain. Les données de jobs sont simulées. Pour le run connecté, suis le [Quickstart](../README.md#quickstart), vérifie le backend affiché et prends le `run_id` pour retrouver les prévisions en SQL.

Le [backtest réel](../src/run_backtest_real.py) rejoue 366 décisions sur les étés 2018–2020. L’artefact versionné mesure **17 568 heures appariées**, une MAE q50 de **2 204 MW** et une couverture q10–q90 de **74,3 %** pour 80 % nominal. La latence moyenne **54,9 ms** mesure l’appel d’inférence Timestral sur CPU, hors chargement des poids et parcours agent complet. Le score de dispatch confronte les fenêtres proposées aux quarts d’heure 4CP officiels, à distinguer du score de prévision horaire. [Artefact du backtest](../data/backtest_results_2018_2020.json) · [Vues analytiques](../sql/02_analytics_views.sql)

## 4. Ce qui compte avant un pilote

- **Disponibilité des données.** Le backtest publié découpe l’archive à l’heure de décision. La vue `ercot_hourly_as_of` permet un contrôle plus strict quand les vintages et les heures de publication sont connus. Un cutoff sur l’heure mesurée ne suffit pas à prouver que chaque valeur révisée était publiée lors de la décision. [Protocole point-in-time](../BACKTESTING.md)
- **Alignement de l’heure cible.** L’UDF ancre l’horizon sur la dernière observation et écarte les pas déjà écoulés. Le fallback Python l’ancre aujourd’hui sur le cutoff. Quand la dernière mesure est retardée, il faut harmoniser ces deux chemins avant de comparer leurs créneaux. [Implémentations](../src/forecast.py)
- **Vrai effacement.** La démo s’arrête à l’approbation humaine en sandbox. Un pilote devra mesurer les MW au compteur du site, contrôler la reprise des jobs et confirmer l’éligibilité au tarif. [Fiche métier](COUPE_LES_GPU_FICHE_ORALE.md)
