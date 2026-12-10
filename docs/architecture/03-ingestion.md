# 03 - Pipeline d'ingestion

**Statut** : semaine 49 de 2026 (phase 2 : ingestion)

## Schéma du pipeline

```mermaid
flowchart TD
  pdf["data/raw/*.pdf\nProgrammes 8 candidats"] --> extract["pypdf\nExtraction texte par page"]
  extract --> chunk["Chunking\n~800 tokens, overlap 100\nheuristique mot=token"]
  chunk --> embed["API Mistral\nmistral-embed (1024d)\ndepuis le serveur uniquement"]
  embed --> pg["PostgreSQL + pgvector\ntable chunks\nindex HNSW (cosinus)"]
  pg --> check["Sanity check\nnearest neighbor\n(script --check)"]
```

## Explication (5-10 lignes)

Le pipeline lit les PDF de `data/raw` (noms normalisés `<Prenom>-<Nom>-<Type>.pdf`), extrait le texte page par page avec `pypdf`, puis le découpe en chunks d'environ 800 tokens avec un recouvrement de 100 tokens pour ne pas couper les idées à la frontière des chunks. Chaque chunk est envoyé à `mistral-embed` (dimension 1024) **depuis le script serveur uniquement** : la clé API vit dans le `.env`, jamais dans du code client ni dans Git. Les chunks sont upsertés dans la table `chunks` de PostgreSQL/pgvector avec leur vecteur ; la clé unique `(source_file, chunk_index)` rend l'ingestion idempotente (relançable sans doublons). L'index HNSW en distance cosinus (`<=>`) permet la recherche de plus proches voisins à grande échelle. Le mode `--check` sert de garde-fou : le plus proche voisin d'un chunk doit être un chunk cohérent du même candidat/thème.

## Schéma de la table `chunks`

```mermaid
erDiagram
  CHUNKS {
    bigserial id PK
    text candidat
    text source_file
    int page_start
    int page_end
    int chunk_index
    text texte
    vector embedding
    timestamptz created_at
  }
```

- `UNIQUE (source_file, chunk_index)` : idempotence de l'ingestion.
- Index HNSW `vector_cosine_ops` : recherche ANN en distance cosinus.
- `candidat` : slug dérivé du nom de fichier, filtrable par candidat.

## Leçons techniques (semaine 50 de 2026) : idempotence partielle de l'upsert

**Leçon 1 : l'idempotence ne couvre que les colonnes du `DO UPDATE SET`.**

L'upsert `ON CONFLICT (source_file, chunk_index) DO UPDATE` mettait à jour `texte` et `embedding` mais **pas `candidat`**. Corriger le calcul du slug dans le code puis ré-ingérer ne changeait donc **rien en base** pour les lignes existantes : une colonne dérivée calculée à l'ingestion doit figurer dans le `DO UPDATE SET`, sinon une correction de son calcul ne se propage jamais aux lignes déjà stockées. Règle retenue : toute colonne dérivée de l'ingestion est listée dans le `DO UPDATE SET`.

**Leçon 2 : la casse est le bug silencieux des regex.**

Le slug était calculé par `re.sub(r"-(programme|patrimoine).*", ...)` sur des fichiers nommés `...-Programme.pdf`, `...-Declaration.pdf` (majuscules). `re.sub` étant sensible à la casse par défaut, **aucun suffixe n'était jamais retiré** : tous les slugs en base contenaient `-programme` ou `-declaration` depuis la semaine 49, sans aucune erreur. Correctif : `flags=re.IGNORECASE` + test unitaire de régression sur le slug. Un `re.sub` qui ne matche pas retourne la chaîne inchangée, il ne prévient jamais.

```mermaid
flowchart LR
  fix["Correction du calcul de slug\ndans ingest.py"] --> rerun["Ré-ingestion\n(idempotente)"]
  rerun --> upsert["ON CONFLICT ... DO UPDATE\nSET candidat = EXCLUDED.candidat"]
  upsert --> base["Slugs corrigés en base\n(8 candidats propres)"]
  rerun -. "sans la correction de l'upsert" .-> stale["Lignes existantes inchangées\n(ancien slug conservé)"]
```

H5 (slug résiduel) est résolue le 10/12/2026 ; l'hypothèse « slug dérivé du nom de fichier » reste valable pour le MVP, table de référence `candidats` toujours prévue au front.

## Hypothèses simplifiantes posées pour le MVP ⚠️

> **Objet de cette section** : rendre explicites les raccourcis volontaires du MVP, pour les revisiter facilement au passage vers un produit final. Chaque hypothèse indique le déclencheur qui doit pousser à la revoir.

| # | Hypothèse simplificatrice | Conséquence si elle devient fausse | Déclencheur de révision |
|---|---------------------------|-----------------------------------|--------------------------|
| H1 | Chunking par heuristique **mot = token** (pas de vrai tokenizer) | Les tailles réelles de chunks varient (un token ≠ un mot, ~0,75 mot en français) ; chunks parfois trop longs pour le contexte LLM | Évals phase 5 : chunks mal découpés ou réponses tronquées → passer au `SentenceSplitter` LlamaIndex |
| H2 | Paramètres **800 tokens / overlap 100** fixes, identiques pour tous les documents | Les programmes courts et longs sont traités pareil ; pas d'adaptation par structure de document | Évals : retrieval bruité → tester plages (500-1000) et overlap 10-15 % |
| H3 | Extraction texte **monocolonne, ordre de lecture linéaire** (pypdf) | PDF avec tableaux, encadrés ou mise en page 2 colonnes → texte incohérent dans le chunk | Chunks illisibles à l'échantillonnage → OCR/parser plus robuste (ex. Docling, PyMuPDF) |
| H4 | Le texte de page est net (pas de nettoyage : en-têtes, pieds de page, numéros de page) | Le bruit de mise en page pollue les embeddings | Échantillonner des chunks : si bruit visible → ajout d'une étape de nettoyage (regex/cleanup) |
| H5 | Slug candidat **dérivé du nom de fichier** (pas de table de référence candidats) | Renommage de fichier ou coquille → slug incohérent, filtres cassés ; pas de libellé d'affichage lisible | Dès le front : créer une table `candidats (slug, nom_affiche)` et référencer `candidat_id` |
| H6 | Pas de **métadonnée thématique** sur les chunks | Filtrage par thématique impossible dans le retrieval (prévu en phase 3 : à ajouter) | Avant la phase retrieval+génération : enrichir l'ingestion (classification par thématique ou par section du programme) |
| H7 | Index HNSW créé **immédiatement**, paramètres par défaut | Sur un gros volume, l'index serait plus précis s'il était créé après les inserts (listes IVF/HNSW calibrées) | Passage à l'échelle : recréer l'index après ingestion massive, calibrer `m`/`ef_construction` |
| H8 | Ingestion **totale et manuelle** (pas d'incrémental, pas de détection de nouveau/ changé) | Relancer ingère tout à nouveau (idempotent grâce à l'upsert, mais coûte des appels embeddings inutiles) | Phase scraping planifié : détection par hash de fichier/contenu pour n'embedder que le changé |
| H9 | Les données sources sont **statiques et fiables** (pas de versioning des programmes) | Pas de suivi des mises à jour d'un même programme | Scraping : ajouter `version` / `date_collecte` dans la table et garder l'historique |
| H10 | Pas de garde-fou sur le **coût/quotas API** pendant l'ingestion (pas de batching rétry) | Un échec API en cours de route → relancer tout le fichier | Volumes plus grands : retry par chunk, checkpoint de reprise, log des coûts |

**Convention** : toute future hypothèse simplificatrice ajoutée à ce document (ou aux suivants) doit figurer dans ce type de tableau avec son déclencheur de révision, pour que le passage MVP → produit final soit un checklist plutôt qu'une archéologie.

## Choix de chunking (décision MVP)

- Taille ~800 tokens / overlap 100 : compromis classique pour des programmes électoraux (paragraphes argumentés). Trop petit = contexte fragmenté ; trop grand = retrieval bruité. → hypothèses **H1/H2** ci-dessus.
- Heuristique mot=token pour le MVP ; passage à un vrai tokenizer (`SentenceSplitter` LlamaIndex) si les évaluations de la phase 5 montrent des chunks mal découpés.
