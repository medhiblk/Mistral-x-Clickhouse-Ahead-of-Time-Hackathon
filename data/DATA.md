# Données ERCOT en temps réel

**Pour récupérer les données** — [ERCOT System-Wide Demand (NP6-235-CD)](https://www.ercot.com/mp/data-products/data-product-details?id=NP6-235-CD). Le rapport public publie chaque heure la demande réelle agrégée du réseau, par intervalle de 15 minutes sur la dernière heure. ERCOT liste les formats CSV, XML et ZIP.

**Pour voir la charge en direct** — [Tableau de bord ERCOT System-Wide Demand](https://www.ercot.com/gridmktinfo/dashboards/systemwidedemand). Le graphique affiche la charge mesurée et la charge prévue.

**URL JSON du tableau de bord** — [todays-outlook.json](https://www.ercot.com/api/1/services/read/dashboards/todays-outlook.json). L’accès direct au JSON reste à confirmer depuis l’environnement d’ingestion. Pour une intégration fondée sur un produit documenté, utiliser le rapport NP6-235-CD ci-dessus.

Pour constituer un historique des mises à jour, conserver chaque rapport avec l’heure de fin d’intervalle et l’heure de première collecte. Pour le backtest 4CP, utiliser les [intervalles officiels de règlement ERCOT](https://www.ercot.com/mktinfo/data_agg/4cp) et les [archives horaires ERCOT](https://www.ercot.com/gridinfo/load/load_hist/).
