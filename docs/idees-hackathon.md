# Dix idées pour le hackathon Ahead of Time

Chaque idée associe une prévision à une décision concrète qu’un opérateur peut accepter ou rejeter. Les métriques ci-dessous sont des objectifs de validation.

| Idée | Données | Prévision Timestral | Décision proposée par Mistral Large 4 | Démo et validation |
| --- | --- | --- | --- | --- |
| Orbital Sentinel | GFZ Kp et replay Starlink | Kp à 3–12 h | Soumettre un report du déploiement à l’opérateur en simulation. | Délai d’alerte et fausses alertes sur plusieurs fenêtres historiques. |
| StockPilot | M5, ventes Walmart | Demande quotidienne par produit et magasin | Répartir le stock disponible et proposer les commandes. | Ruptures et coût de surstock simulés face à une règle fixe. |
| On-Call Radar | Métriques et traces ClickStack/OpenTelemetry | Latence p95 et taux d’erreur à 30 min | Comparer une montée en capacité, un retour de version ou l’attente dans un bac à sable. | Délai d’alerte et précision sur des incidents rejoués. |
| GridFlex | ERCOT, météo et production solaire | Charge nette à 24 h par zone | Proposer une fenêtre de report de consommation. | Réduction simulée du pic face à un horaire fixe. |
| GreenWindow | solar_1h et historique de consommation des traitements | Production disponible sur les prochaines heures | Planifier les traitements batch sur les heures les plus favorables. | Part solaire estimée à échéances et charge de calcul égales. |
| PyPI Breakout | Agrégats quotidiens ClickPy | Croissance des téléchargements par paquet à 14 jours | Prioriser un paquet pour une intégration ou un tutoriel. | Précision du top 10 sur les hausses durables, face au classement par volume. |
| Agent Budget Guard | Traces Langfuse et scores d’évaluation | Coût et latence par workflow sur les prochaines 24 h | Proposer un modèle moins coûteux ou réutiliser les résultats mis en cache. | Économies et qualité mesurée lors d’un replay comparatif. |
| VéloBalance | mexico_city_bikes | Départs et retours horaires par station | Proposer des transferts de vélos entre stations. | Trajets non servis en simulation, à budget de redistribution égal. |
| TaxiPulse | uber_tlc_hourly | Demandes de courses à 2 h par zone | Proposer le repositionnement d’une partie de la flotte. | Temps d’attente simulé et kilomètres à vide face à une répartition fixe. |
| FX Buffer | exchange_rate et factures synthétiques | Taux de change à 7 jours pour les devises à payer | Comparer des scénarios de paiement et de réserve de trésorerie. | Écart budgétaire simulé face à une politique à date fixe. |

## Implémentation commune

Stocker les observations, les prévisions horodatées et les décisions dans ClickHouse. Tracer les appels et évaluations dans Langfuse. Rejouer une période historique en utilisant uniquement les données disponibles à chaque instant, puis comparer Timestral à une référence simple. Soumettre les décisions à une validation humaine et exécuter les actions en simulation.

**Pour continuer le prototype actuel**, choisir Orbital Sentinel et comparer Timestral à la prévision par persistance déjà en place. **Pour repartir sur un jeu de données du hackathon**, StockPilot et VéloBalance offrent chacun une décision facile à montrer et une métrique à mesurer.

Sources et jeux de données dans le [resource pack](resource-pack.md) et les [slides](hackathon-slides.md).
