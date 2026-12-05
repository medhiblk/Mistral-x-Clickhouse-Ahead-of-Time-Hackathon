# Orbital Sentinel — le même orage vu des États-Unis et de France

Le 3 février 2022 à **18 h 13 UTC**, SpaceX a lancé **49 satellites Starlink** sur une orbite de déploiement d’environ **210 × 350 km**. La traînée atmosphérique accrue pendant l’épisode géomagnétique a contribué à la perte de **38 satellites**. [Étude archivée par la NOAA](https://repository.library.noaa.gov/view/noaa/53091) · [Heure du lancement](https://doi.org/10.1029/2022SW003330)

## Mesures pour le replay

Le Kp est un indice planétaire. Les colonnes FRD et CLF donnent l’amplitude locale du champ horizontal au sol sur le même créneau de trois heures, en nanoteslas. Je la calcule comme le maximum moins le minimum de `√(X² + Y²)` à partir des mesures à une minute. Les quatre créneaux affichés contiennent chacun 180 mesures valides par station.

| Créneau UTC | Kp planétaire | FRD · Fredericksburg, États-Unis | CLF · Chambon-la-Forêt, France |
| --- | ---: | ---: | ---: |
| 3 fév. 09–12 h | 5,33 | 63,8 nT | 46,3 nT |
| 3 fév. 15–18 h | 3,00 | 18,5 nT | 40,7 nT |
| 4 fév. 15–18 h | 5,33 | 66,8 nT | 42,5 nT |
| 4 fév. 21–00 h | 4,00 | 54,1 nT | 55,2 nT |

Sources de données — [GFZ Kp, CC BY 4.0](../../public/kp.json) · [USGS FRD via INTERMAGNET](https://imag-data.bgs.ac.uk/GIN_V1/GINServices?Request=GetData&format=IAGA2002&observatoryIagaCode=FRD&samplesPerDay=1440&publicationState=definitive&dataStartDate=2022-02-03&dataDuration=2) · [IPGP CLF via INTERMAGNET, conditions BCMT](https://www.bcmt.fr/termsofuse.html) · [Téléchargement CLF](https://imag-data.bgs.ac.uk/GIN_V1/GINServices?Request=GetData&format=IAGA2002&observatoryIagaCode=CLF&samplesPerDay=1440&publicationState=definitive&dataStartDate=2022-02-03&dataDuration=2)

## Démo en une minute

1. Lance le [tableau de bord](../../README.md#run-locally) et place le curseur au **3 février à 12 h UTC**. Le Kp du créneau écoulé atteint **5,33** et franchit le seuil NOAA G1. À **18 h UTC**, juste avant le lancement, il est revenu à **3,00**, tandis que la variation au sol diffère entre FRD et CLF. [Échelle NOAA](https://www.spaceweather.gov/noaa-scales-explanation)
2. Clique sur **Feb 4 · Disturbance**. Le Kp remonte à **5,33**. Dans le scénario à **210 km**, approuve ou rejette la proposition simulée de revoir le calendrier de déploiement.
3. Termine par le bilan historique de **38 pertes sur 49**. Les deux stations illustrent la variabilité locale au sol. Estimer la traînée en orbite demande des données de densité thermosphérique et de trajectoire. Les séries définitives sont rétrospectives, avec une disponibilité supposée à la fin de chaque créneau dans le replay.

Les deux séries de stations sont présentées dans ce document. Le tableau de bord utilise le Kp planétaire et une prévision de référence par persistance.
