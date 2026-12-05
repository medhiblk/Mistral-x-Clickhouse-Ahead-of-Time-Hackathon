# COUPE LES GPU — le problème réel et comment le défendre

## Le sujet en une phrase

Pour un datacenter texan dont le tarif dépend des pics ERCOT, décider chaque matin **s’il faut décaler des calculs GPU flexibles, de combien de MW et pendant quel créneau**, sans perturber les services clients.

## Le problème réel

- **Qui décide ?** Le responsable énergie du site, avec l’équipe qui exploite le cluster GPU. L’un connaît le contrat et le compteur, l’autre sait quels jobs peuvent attendre et reprendre.
- **Qu’est-ce qui coûte ?** Le 4CP historique retient le quart d’heure de plus forte charge du système chaque mois de juin à septembre. Pour les sites soumis à une composante tarifaire indexée sur le 4CP, la puissance appelée au compteur pendant ces quatre quarts d’heure entre dans la base de facturation du transport. Le pic est commun au réseau et chaque client a sa propre puissance mesurée à cet instant. Le tarif exact dépend du site, du fournisseur et de la classe tarifaire. [Règle PUCT §25.192](https://ftp.puc.texas.gov/public/puct-info/agency/rulesnlaws/subrules/electric/25.192/25.192.pdf) · [Calculs ERCOT](https://www.ercot.com/mktinfo/data_agg/4cp)
- **Pourquoi c’est difficile ?** Le pic du mois n’est connu qu’après coup. Décaler des jobs trop souvent coûte du temps GPU et peut déplacer le problème vers l’heure de reprise. Décaler trop tard peut laisser le site à pleine puissance pendant le quart d’heure qui compte. L’inférence temps réel et les jobs sans checkpoint récent restent protégés.

## Comment on y répond

1. **Prévoir le risque.** ClickHouse agrège la charge horaire des huit zones à partir des données admissibles au cutoff. À 6 h, Timestral produit une prévision à 48 h et ses quantiles. On compare la distribution à un seuil construit avec le maximum du mois déjà observé et un repère des années précédentes. Le score indique un risque de franchissement. Estimer la probabilité que ce soit *le* pic définitif du mois demanderait une autre calibration.
2. **Choisir une fenêtre et un volume.** Une règle compare le coût du report à l’avantage tarifaire conditionnel et tient compte du budget d’heures restant. Mistral propose un créneau et des jobs. Le Critic vérifie en code le SLA, les checkpoints et le budget. Le responsable approuve ou refuse dans le bac à sable. Langfuse conserve la trace. [Architecture et code](../README.md#architecture-5-agent-anti-slop-loop)
3. **Vérifier sur le compteur.** En exploitation, il faudrait mesurer la baisse au compteur du site, confirmer les délais de descente et de reprise, puis reprendre les jobs par paliers. Le contrôle par job donne une estimation de la puissance flexible. L’éligibilité au tarif et la baisse réelle du compteur déterminent le gain.

## Les chiffres à savoir expliquer

Pour un exemple à **25 MW pendant 2 h**, le coût simulé est **25 × 2 × 250 = 12 500 $**. Si les 25 MW sont entièrement effacés pendant l’un des quatre quarts d’heure, la demande moyenne 4CP baisse de **6,25 MW**. Avec l’hypothèse de **70 000 $/MW par an**, l’avantage brut conditionnel vaut **437 500 $**. Le rapport coût/avantage est d’environ **2,9 %**. La politique de la démo applique en plus un **plancher de 25 %** au score pour éviter de dépenser trop vite son budget d’heures. Le modèle financier suppose une composante tarifaire linéaire et des pics inchangés après simulation. [Hypothèses dans le code](../src/contracts.py) · [Règle du backtest](../src/run_backtest_real.py)

**Ce que les résultats montrent.** Sur 12 pics historiques entre 2018 et 2020, la politique probabiliste en couvre **8 avec 146 h** de délestage simulé. La règle médiane q50 en couvre **5 avec 60 h**. Elles ont le même plafond de **18 h par mois** et utilisent des volumes d’heures différents. Le gain net simulé dépend du tarif et du coût de report choisis. Pour isoler l’intérêt des quantiles, il faudrait aussi comparer à volume d’heures égal et face aux alertes existantes des fournisseurs. [Résultats et hypothèses](../data/backtest_results_2018_2020.json) · [Exemple d’alertes 4CP existantes](https://commercial.vistracorp.com/resources/4-coincident-peak/)

**Le cas à montrer au jury.** Le 8 juin 2020, le risque déclenche une alerte alors que la médiane reste sous le seuil. Le backtest rate le quart d’heure d’une heure à cause du placement de sa fenêtre. La fenêtre affichée dans le replay de démo le couvre. C’est la différence entre **prédire une journée à risque et choisir un créneau exploitable**. Les données de prévision sont horaires et les labels de règlement sont à 15 minutes. Un pilote demanderait de la télémétrie au quart d’heure, des publications horodatées et une validation indépendante du contrat. [Résultats et cas du 8 juin](../README.md#verified-slide-13-wins--honest-limitations-evidence-beats-polish)

## Pitch de 30 secondes

> Au Texas, la facture de transport de certains gros consommateurs dépend de ce qu’ils consomment pendant quatre quarts d’heure de pointe. Le problème, c’est qu’on ne connaît ces quarts d’heure qu’après coup. Notre outil prévoit le risque, propose de décaler seulement les calculs GPU qui peuvent reprendre, puis laisse l’opérateur valider. Sur trois étés rejoués, la règle probabiliste couvre huit pics sur douze, contre cinq pour la règle médiane, avec un budget maximal commun. La prochaine étape est de valider la baisse au compteur et le gain sur un vrai contrat.

**Si on te demande ce qui change avec le 12CP.** Le dépôt permet de simuler la sensibilité au nombre de pics. La proposition du dossier 58000 touche aussi à la durée des intervalles et à un minimum facturable pour certains gros consommateurs. Si ce minimum domine, réduire le pic peut ne presque rien changer à la facture. Le modèle de tarif complet reste donc à valider avant déploiement. [Proposition officielle publiée au Texas Register](https://www.sos.state.tx.us/texreg/pdf/backview/0724/0724is.pdf#page=33)
