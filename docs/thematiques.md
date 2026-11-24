# Thématiques de campagne

Les 5 thématiques retenues pour le périmètre du MVP. Elles servent de colonne
vertébrale au pipeline : métadonnées de chunking lors de l'ingestion, filtres de
retrieval, structure du jeu de questions-réponses de référence pour l'évaluation.

## Liste officielle

| # | Thématique | Slug (métadonnée) |
|---|---|---|
| 1 | Environnement | `environnement` |
| 2 | Énergie | `energie` |
| 3 | Pouvoir d'achat | `pouvoir-achat` |
| 4 | Retraites | `retraite` |
| 5 | Europe | `europe` |

Toute autre thématique rencontrée dans les programmes est considérée
**hors périmètre** pour le MVP (ex. sécurité, immigration, santé, éducation).
Un passage hors périmètre peut être indexé sans étiquette de thématique, mais
ne doit pas être forcé dans l'une des cinq ci-dessus.

## Définitions et frontières

Pour éviter les recouvrements lors de l'étiquetage des chunks et des questions
d'évaluation, chaque thématique est bornée explicitement :

### 1. Environnement (`environnement`)

Englobe le traitement des sujets liés à la protection de l'environnement,
la biodiversité, la transition écologique, l' agriculture, la transition
démographique/écologique, et la politique de l'eau (dans la mesure où
l'agriculture reste un sujet environnemental et non énergétique).

**Exclusions** : tout ce qui relève de la production d'énergie passe en
`energie`, même si le contexte écologique est présent (ex. sortie du
charbon pour raisons climatiques → priorité à `energie` si le passage
traite principalement du mix énergétique, à `environnement` s'il traite
de l'empreinte carbone globale).
Frontière possible à documenter dans les chunks en cas d'ambiguïté :
si un passage couvre les deux à parts égales, appliquer la thématique
principale (celle qui occupe la majorité du passage) et noter
`secondary_thematique` avec l'autre.

### 2. Énergie (`energie`)

Englobe le mix énergétique, le nucléaire, les énergies renouvelables,
la production/consommation d'énergie, la stratégie énergétique nationale,
l'indépendance énergétique, la régulation du secteur de l'énergie.

**Exclusions** : les sujets de facture/prix pour le consommateur basculent en
`pouvoir-achat` (ex. « gel du prix du gaz » → `pouvoir-achat` si l'angle est
le Budget des ménages, `energie` si l'angle est la politique sectorielle).
La question de la sortie des énergies fossiles pour raison climatique peut
apparaître ici avec `secondary_thematique: environnement`.

### 3. Pouvoir d'achat (`pouvoir-achat`)

Englobe les revenus des ménages, la fiscalité directe/indirecte sur les
ménages, les prix de consommation, l'emploi et le salaire minimum, les
prestations sociales, le coût du logement au quotidien.
C'est la thématique la plus « Budget des ménages » : elle couvre tout ce qui
touche le portefeuille du citoyen.

**Exclusions** : les mesures ciblant les entreprises (charges, fiscalité
productive), hors périmètre du MVP, à ne pas forcer ici. Les sujets
immigration/sécurité avec angle économique (ex. « budget de la sécurité »)
restent hors périmètre, pas dans `pouvoir-achat`.

### 4. Retraites (`retraite`)

Englobe l'âge de départ, le montant des pensions, les régimes spéciaux,
la répartition/capitalisation, le financement du système, la réforme des
retraites, les complémentaires.

**Exclusions** : les questions d'emploi/salaire en général, à laisser en
`pouvoir-achat` ou hors périmètre, sauf si le passage traite explicitement
des cotisations/retraites.

### 5. Europe (`europe`)

Englobe la construction européenne, la politique étrangère européenne de la
France, le rapport aux institutions de l'UE, la souveraineté nationale face
à l'UE, le budget européen, l'euro (dans la mesure où il ne s'agit pas d'une
mesure de pouvoir d'achat pour les ménages).

**Exclusions** : politique étrangère hors UE (OTAN, Russie, Chine),
hors périmètre du MVP.

## Utilisation dans le pipeline

- **Ingestion** : chaque chunk est étiqueté avec sa `thematique` principale
  (ou `null` si hors périmètre/ambigu), issue du parsing par section du
  programme, avec en garde-fou une détection par mots-clés/LLM si la
  structure du PDF ne permet pas un découpage fiable par sections.
- **Retrieval** : filtrable par `thematique` et par candidat.
- **Évaluation** : les 30-50 questions-réponses de référence seront
  réparties de façon homogène sur les 5 thématiques (ex. 8-10 par
  thématique), plus quelques questions hors périmètre pour tester les
  garde-fous de refus.
- **Génération** : la synthèse comparative doit citer explicitement la
  thématique interrogée et refuser de extrapoler sur les autres thématiques
  sans citation.

## Mot-clés de recours (aide au parsing)

Si une section n'est pas clairement titrée, ces mots-clés aident l'étiquetage :

- `environnement` : climat, biodiversité, écologie, pollution, CO2, agriculture
- `energie` : nucléaire, renouvelable, électrique, mix énergétique, réacteur
- `pouvoir-achat` : impôt, taxe, salaire, prix, pouvoirs d'achat, TVA, ménages
- `retraite` : retraite, pension, âge légal, régime spécial, cotisation
- `europe` : UE, Europe, euro, Bruxelles, traité, souveraineté
