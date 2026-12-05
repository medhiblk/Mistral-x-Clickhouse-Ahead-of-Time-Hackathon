# COUPE LES GPU — benchmark ERCOT et solutions existantes

Deux questions différentes se posent. **La charge horaire est-elle bien prévue ?** On mesure l’erreur en MW ou en pourcentage. **L’alerte permet-elle de couvrir le quart d’heure 4CP ?** On mesure les événements couverts, les faux déclenchements, les heures mobilisées et le délai d’alerte.

## Précision de charge mesurée sur les données publiques ERCOT

J’ai comparé la prévision J−1 d’ERCOT et la règle **J−7** sur les mêmes **5 856 heures** de juin à septembre 2019 et 2020. Les observations et prévisions proviennent des fichiers EIA-930 (`ERCO`).

| Été | Heures appariées | ERCOT J−1 · MAE / MAPE | J−7 · MAE / MAPE |
| --- | ---: | ---: | ---: |
| 2019 | 2 928 | 1 218 MW / 2,35 % | 3 325 MW / 6,40 % |
| 2020 | 2 928 | 1 104 MW / 2,18 % | 4 783 MW / 9,53 % |
| **Total** | **5 856** | **1 161 MW / 2,27 %** | **4 054 MW / 7,96 %** |

**Reproduction.** Prendre les quatre fichiers semestriels, filtrer `Balancing Authority = ERCO`, joindre sur `UTC Time at End of Hour` et garder les 2 928 heures par été, de 06:00 UTC le 1er juin à 05:00 UTC le 1er octobre inclus. Comparer `Demand Forecast (MW)` à `Demand (MW)`. Pour J−7, prendre la demande mesurée 168 heures plus tôt. MAE = moyenne de l’écart absolu. MAPE = moyenne de l’écart absolu divisé par la demande observée. La date de publication précise de chaque version J−1 reste à vérifier pour un backtest avec cutoff commun. [EIA-930](https://www.eia.gov/electricity/930-content/about.html) · [2019 S1](https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_BALANCE_2019_Jan_Jun.csv) · [2019 S2](https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_BALANCE_2019_Jul_Dec.csv) · [2020 S1](https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_BALANCE_2020_Jan_Jun.csv) · [2020 S2](https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/EIA930_BALANCE_2020_Jul_Dec.csv)

Le rapport interne S2 mesure **2 115 MW de MAE** pour Timestral avec 2 880 heures de contexte, contre **2 205 MW** avec 720 heures, sur le test **2019–2020 à 48 h**. La référence ERCOT ci-dessus est une prévision **J−1** et s’appuie sur la série EIA. Un classement Timestral–ERCOT exige les mêmes heures cibles, le même cutoff et la même série observée. [Rapport interne](../FORECASTING_REPORT.md#113-context-length-selection-on-tuning-test-reported-once)

## Alertes 4CP et solutions concurrentes

| Solution | Résultat publié ou recalculé | Ce que le résultat mesure |
| --- | --- | --- |
| [COUPE LES GPU · S2](../FORECASTING_REPORT.md) | À **12 h/mois**, **7/8** pics couverts pour la variante calibrée contre **5/8** pour la référence interne. | Couverture de l’intervalle officiel. Test intraday à dépense d’heures égale, étés 2019–2020. |
| [GridShield](https://github.com/Duflosth/gridshield-ahead-of-time#verified-causal-backtest-scorecard-20182020-real-ercot-8-zone-load) | **6/12** pics couverts, **72 h** mobilisées. | Replay 2018–2020 et décision la veille à 18 h. Le budget, les coûts et le cutoff diffèrent du S2. |
| [Amperon Peak Alerts](https://6647556.fs1.hubspotusercontent-na1.net/hubfs/6647556/Peak%20Alerts%202023%20Performance%20Reports.pdf#page=1) | Été 2023, **4/4 journées de pic** détectées en J−1, **8 fausses alertes**. Soit **4/12 = 33 %** des alertes correctes, selon le rapport du fournisseur. | Détection de la journée. Les chiffres cités ne mesurent pas la couverture de tout le quart d’heure. |
| [Enverus 4CP Alerts](https://www.enverus.com/blog/precision-power-forecasting-ercot-peak-day-identification-2026/) | Pour le **24 août 2026**, le fournisseur rapporte **0,48 % de MAPE horaire sur la journée**, contre **0,88 %** pour ERCOT. Il indique **17 heures d’alerte** sur le mois. | Étude de cas d’une journée. Le jour a été annoncé la veille et l’heure le matin même. |
| [Vistra 4CP Service](https://commercial.vistracorp.com/resources/4-coincident-peak/) | Alertes à l’approche d’un pic, puis estimation des heures à risque le jour même. Je n’ai pas trouvé de score chiffré sur la page du service. | Service commercial existant, utile pour comparer le parcours opérateur. |

## Prochain test comparable

Rejouer les prévisions J−1 d’ERCOT, Timestral et J−7 à partir d’un cutoff commun la veille, sur les mêmes heures 2019–2020. Geler les seuils sur des années antérieures. Appliquer à chaque prévision la même règle de décision, la même durée de fenêtre et le même budget d’heures consommées. Publier MAE et MAPE sur les mêmes cibles, puis les pics 4CP couverts, les alertes hors pic, le délai et la valeur nette simulée. Pour ajouter les fournisseurs au même classement, il faudrait leurs historiques d’alertes complets et horodatés sur les mêmes étés.

**Positionnement.** Les alertes 4CP existent déjà. Ce que COUPE LES GPU apporte au datacenter, c’est un plan par job et par créneau, vérifié contre les SLA et les checkpoints avant validation humaine. Les résultats disponibles soutiennent la comparaison interne. L’avantage sur une solution commerciale reste à mesurer.
