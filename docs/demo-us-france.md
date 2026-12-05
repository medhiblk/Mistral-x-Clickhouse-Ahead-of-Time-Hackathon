# PharmaStock — anticiper la demande d’amoxicilline

Fin 2022, la FDA a signalé une pénurie aiguë de poudre d’amoxicilline pour suspension orale. En France, l’ANSM a documenté des tensions d’approvisionnement touchant plusieurs présentations. La démo place un responsable des stocks face à la question suivante. Quand demander aux fournisseurs de confirmer leurs capacités pour la période suivante ? [FDA, novembre 2022](https://www.fda.gov/regulatory-information/search-fda-guidance-documents/compounding-certain-beta-lactam-products-shortage-under-section-503a-federal-food-drug-and-cosmetic) · [ANSM, décembre 2022](https://ansm.sante.fr/uploads/2022/12/23/tensions-en-amoxicilline-reunion-parties-prenantes-21-12-2022-3.pdf)

| Année | France · boîtes délivrées et remboursées | États-Unis · délivrances facturées à Medicare Part D |
| --- | ---: | ---: |
| 2020 | 32 719 763 | 6 926 819 |
| 2021 | 35 681 880 | 7 696 890 |
| 2022 | 43 612 876 | 8 338 011 |
| 2023 | 42 796 644 | 9 026 776 |
| 2024 | 47 224 819 | 9 463 530 |

Extraction — France, fichiers nationaux ATC5 d’Open Medic, code `J01CA04`, champ `BOITES`. États-Unis, CMS, lignes `Amoxicillin` et `Overall` tous fabricants, champs `Tot_Clms_2020` à `Tot_Clms_2024`. Les unités et les populations couvertes diffèrent. On compare donc les évolutions au sein de chaque série. [Open Medic ATC5](https://www.assurance-maladie.ameli.fr/etudes-et-donnees/open-medic-depenses-beneficiaires-medicaments) · [CMS Medicare Part D](https://data.cms.gov/summary-statistics-on-use-and-payments/medicare-medicaid-spending-by-drug/medicare-part-d-spending-by-drug/)

## Démo en une minute

1. **Masquer 2024.** Prendre le dernier volume publié, celui de 2023, comme prévision de référence pour chaque marché.
2. **Révéler 2024.** Les volumes observés dépassent la référence de **4 428 175 boîtes (+10,3 %)** en France et de **436 754 délivrances (+4,8 %)** dans Medicare Part D.
3. **Simuler la décision.** Demander une revue des stocks et des délais par présentation avant de proposer une commande. Les agrégats annuels couvrent plusieurs formes et dosages. Pour une alerte de rupture en officine, il faut des données plus fréquentes sur les délivrances, les stocks et les délais fournisseurs.

Les chiffres mesurent les délivrances observées. La demande non satisfaite pendant une pénurie reste inconnue. Ce replay mesure une référence simple sur une année tenue à l’écart. L’intégration prévue associe ClickHouse pour les séries, Timestral pour la prévision, Mistral pour la décision simulée et Langfuse pour les traces.
