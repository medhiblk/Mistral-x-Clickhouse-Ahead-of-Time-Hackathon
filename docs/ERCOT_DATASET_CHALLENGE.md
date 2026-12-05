# COUPE LES GPU — choix des données et cas difficile

**Choix pour la démo** — utiliser la table horaire `ercot` préchargée pour prévoir la charge agrégée, puis évaluer les créneaux recommandés contre les intervalles 4CP ERCOT/PUCT. Garder septembre 2020 comme cas public difficile, distinct du holdout du jury.

| Jeu de données | Usage | Ce qui le met en défaut |
| --- | --- | --- |
| [Table `ercot` du hackathon](HACKATHON_CONTEXT.md) | Signal principal. Huit zones météo, observations horaires, 2004–2021 selon le pack. | Une valeur horaire masque les variations intra-heures. Vérifier les huit zones, les trous, le fuseau et la convention de début ou de fin d’heure avant de calculer le score. |
| [Calculs 4CP ERCOT](https://www.ercot.com/mktinfo/data_agg/4cp) et [rapport révisé PUCT 2020](https://interchange.puc.texas.gov/Documents/51612_55_1120963.PDF) | Labels de validation. Un intervalle de règlement de 15 minutes par mois de juin à septembre. | Quatre labels par été. Trop peu pour entraîner ou calibrer des quantiles. Provenance à rapprocher du document réglementaire avant d’attribuer un résultat financier. |
| [ERCOT NP6-235-CD](https://www.ercot.com/mp/data-products/data-product-details?id=NP6-235-CD) | Charge système opérationnelle à 15 minutes. Candidat pour un futur test à la granularité du 4CP. | Le produit public décrit l’heure la plus récente. Accès historique et concordance avec les labels de règlement à vérifier. [Portail ERCOT](https://www.ercot.com/services/mdt/data-portal) |
| [EIA-930](https://www.eia.gov/electricity/930-content/about.html) | Contrôle indépendant de l’ingestion du signal horaire ERCOT (`ERCO`, type `D`). | La demande horaire en MWh ne donne pas le quart d’heure de règlement. Garder cette série hors des entrées du holdout du jury. |
| [NOAA HRRR](https://rapidrefresh.noaa.gov/hrrr/) | Covariable météo à tester en ablation, si l’adaptateur la supporte. | Joindre par cycle réellement disponible et heure de validité. Les observations ou réanalyses postérieures introduisent une fuite. Un index de prévision à 48 h est accessible pour le cycle du 22 août 2021 à 00 UTC. [Échantillon HRRR](https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.20210822/conus/hrrr.t00z.wrfsfcf48.grib2.idx) |

## Pourquoi septembre 2020 est le meilleur défi public

- **La règle fixe rate le pic.** Le CSV du dépôt place le 4CP de septembre au **1er septembre 2020, 14 h 30 CT**, à **64 829 MW**. Un délestage quotidien de 16 h à 19 h le manque. En vérifiant les 16 lignes du CSV (2018–2021), cinq pics se terminent à une minute différente de 00 et deux intervalles ne sont pas couverts par cette règle horaire. Cela mesure la couverture brute de la règle, sans la comparer au même budget mensuel. [CSV utilisé](../data/ercot_official_4cp.csv)
- **Le signal horaire corrobore la fenêtre.** L’API EIA a fourni 720 heures de septembre en heure locale, sans doublons ni valeurs manquantes. Le maximum est **64 719 MWh** pour l’heure se terminant à **20 h UTC**, soit **15 h CT**. Cette heure contient le quart d’heure du label du dépôt. [Requête EIA reproductible](https://api.eia.gov/v2/electricity/rto/region-data/data/?api_key=DEMO_KEY&frequency=hourly&data%5B0%5D=value&facets%5Brespondent%5D%5B0%5D=ERCO&facets%5Btype%5D%5B0%5D=D&start=2020-09-01T05&end=2020-10-01T05&length=800)
- **La décision doit rester causale.** Comparer J−7, q50, q90 et la règle coût/probabilité avec le même plafond d’heures. Avancer dans l’ordre des dates, verrouiller l’horizon et débiter le budget à chaque décision. Rapporter les pics couverts, les heures déclenchées hors pic, le délai d’alerte, le pinball loss et la valeur nette simulée. La météo se juge séparément avec et sans covariable. Les labels de septembre ne servent qu’au score.

## Deux points à corriger avant d’annoncer un résultat

Le comparateur actuel classe les alertes sur le mois entier avant d’appliquer le plafond. Ce classement rétrospectif sert à la comparaison exploratoire. Un opérateur en temps réel doit décider sans connaître les alertes futures. La fonction de couverture accepte aussi les deux heures voisines pour un pic se terminant à HH:00. Fixer la convention d’étiquetage et exiger que le bloc couvre tout le quart d’heure. Pour des créneaux étiquetés par leur début, un pic à 17 h 00 relève de 16 h 45–17 h 00 et du bloc 16 h 00–17 h 00. [Comparateur actuel](../src/backtest.py)

Les chiffres ci-dessus décrivent un audit des données et des labels. Le score Timestral et les économies de délestage restent à mesurer sur le replay causal.
