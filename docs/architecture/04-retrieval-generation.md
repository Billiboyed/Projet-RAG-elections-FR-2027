# 04 - Retrieval hybride et génération avec citations

**Statut** : V1 semaine 50 de 2026 (dense + génération) ; **V2 semaine 51 de 2026** (retrieval hybride dense + BM25, fusion RRF)

## Schéma du flux de requête

```mermaid
flowchart TD
  q["Question utilisateur\n(python scripts/ask.py)"] --> emb["mistral-embed\nembedding de la question (1024d)"]
  emb --> sql["pgvector\nSELECT ... ORDER BY embedding <=> $1::vector\nLIMIT k (+ filtre candidat optionnel)"]
  sql --> topk["Top-k chunks\ncandidat, source, pages, score, texte"]
  topk --> ctx["Contexte numéroté\n[1] (source, pages) texte ..."]
  ctx --> llm["mistral-small-latest\n+ prompt système strict"]
  q --> llm
  llm --> rep["Réponse citée [n]\nou 'Information absente'"]
```

## Explication (5-10 lignes)

Le script `scripts/ask.py` transforme la question en embedding avec le **même modèle** que l'ingestion (`mistral-embed`, règle 1 : deux vecteurs comparés vivent dans le même espace), puis interroge pgvector avec l'opérateur `<=>` (cosinus), **aligné sur l'index HNSW `vector_cosine_ops`** (règle 2 : l'opérateur de la requête doit correspondre à celui de l'index, sinon pas d'index scan). Le filtre `--candidat` est passé en paramètre SQL (`%s`, jamais par concaténation). Les k chunks deviennent un contexte numéroté `[n] (source, pages)`, envoyé à `mistral-small-latest` avec un prompt système strict : répondre uniquement depuis les extraits, citer `[n]`, et répondre exactement « Information absente des documents fournis » sinon. La génération est optionnelle (`--generer`) : le script reste d'abord un outil de diagnostic du retrieval.

## Lecture des scores cosinus

- Le score affiché est `1 - distance cosinus` : 1 = identiques, 0 = orthogonaux.
- Les similarités sont **écrasées vers le haut** (textes français dans un cône étroit) : deux textes quelconques affichent souvent 0,5-0,6. Repères observés : >0,90 quasi-paraphrase ; 0,75-0,85 même thème ; 0,60-0,75 lien lâche.
- **Le rang relatif est plus fiable que le score absolu** : les évaluations (phase 5) mesureront la précision@k, pas les scores. Un seuil de rejet pour la génération sera calé empiriquement à ce moment.

## Validation du 14/12/2026

| Test | Résultat |
|---|---|
| Question dans les documents (énergie, MLP) | Réponse structurée, citations [n] cohérentes |
| Hors périmètre (quiche lorraine) | « Information absente des documents fournis » malgré chunks renvoyés (scores 0,71-0,73) |
| Sujet politique absent (agriculture, Mélenchon) | Refus propre : le LLM ne bricole pas avec des chunks hors-sujet |

## V2 (semaine 51 de 2026) : retrieval hybride dense + BM25, fusion RRF

`scripts/search.py` ajoute la branche lexicale au retrieval : le BM25 est fourni par le plein texte natif de PostgreSQL (`infra/migrations/002_fts_bm25.sql` : colonne `tsv` générée `to_tsvector('french', texte)` + index GIN), interrogée par `websearch_to_tsquery` et scorée par `ts_rank`. La fusion avec le dense pgvector se fait par **Reciprocal Rank Fusion** : chaque chunk reçoit la somme de 1/(60 + rang) sur les listes où il apparaît. On ne mélange jamais les scores bruts (cosinus et `ts_rank` n'ont pas d'échelle commune), seulement les rangs. `ask.py` réutilise ce retrieval hybride pour la génération.

```mermaid
flowchart TD
  q["Question utilisateur"] --> embq["mistral-embed\nembedding question (1024d)"]
  q --> tsq["websearch_to_tsquery('french', question)"]
  embq --> dense["Dense : pgvector\ncosinus, index HNSW\ntop 20 (+ filtre candidat)"]
  tsq --> bm25["BM25 : tsvector @@ query\nts_rank, index GIN\ntop 20 (+ filtre candidat)"]
  dense --> rrf["Fusion RRF\nscore = Σ 1/(60 + rang)\ntop k"]
  bm25 --> rrf
  rrf --> ctx["Contexte numéroté [n]\n(source, page, texte)"]
  ctx --> llm["mistral-small-latest\nprompt système strict"]
  q --> llm
  llm --> rep["Réponse citée [n]\nou 'Information absente'"]
```

Pourquoi hybride : le dense capte la similarité de sens (paraphrases), le BM25 les mots-clés exacts (noms propres, sigles, chiffres) ; sur le corpus, la requête « énergie nucléaire » voit son top 1 remporté par un chunk **concordant** `dense+bm25`. Validation du 23-30/12/2026 : fusion et filtre `--candidat` conformes ; garde-fou de génération toujours propre (la réponse sur Poutou cite uniquement les chunks Poutou malgré des chunks Arthaud dans le contexte global) ; cas d'observation pour les évals phase 5 : citation `[1][2]` possiblement approximative sur la mesure « retraite à 60 ans » (visible dans [1] seulement).

## Hypothèses simplifiantes posées pour le MVP ⚠️

> Convention : chaque hypothèse indique son déclencheur de révision (cf. 03-ingestion.md).

| # | Hypothèse simplificatrice | Conséquence si elle devient fausse | Déclencheur de révision |
|---|---|---|---|
| H11 | **k=5 par défaut** (fixe, non calibré) | Trop grand = bruit dans le contexte LLM ; trop petit = passages manqués | Évals phase 5 : mesurer précision@k pour k=3/5/8 |
| H12 | ~~**Retrieval dense uniquement**~~ **Résolue en semaine 51 de 2026** : retrieval hybride dense + BM25 (tsvector/GIN), fusion RRF dans `scripts/search.py` | Reranking croisé (rerank.mistral) toujours absent | Évals phase 5 : si le bruit persiste → ajouter un reranker après la fusion RRF |
| H13 | **Pas de seuil de rejet par score** (le garde-fou est uniquement le prompt LLM) | Le retrieval renvoie toujours k chunks, même sans rapport ; le LLM filtre seul | Évals : durcir le prompt ou seuil `score < X → ne pas injecter` |
| H14 | **Détection de candidat non automatique** (filtre `--candidat` manuel) | Question nommant un candidat → retrieval global, bruit des autres candidats | Front/API : parsing de la question ou sélection de candidat dans l'UI |
| H15 | **Prompt system en dur dans le script** (pas de prompt registry) | Itération prompt = modification de code + commit | Multi-questions / A-B testing → externaliser les prompts (fichiers versionnés) |

## Leçons techniques

- **L'opérateur doit matcher l'index** (`<=>` avec `vector_cosine_ops`) : sinon scan séquentiel silencieux.
- **Le top-k renvoie toujours k résultats** : jamais de seuil implicite, le tri pertinent/inpertinent est délégué au prompt puis aux évals.
- **Le garde-fou prompt fonctionne** : refus propres sur questions hors périmètre et hors-candidat, mais c'est une barrière LLM, pas une garantie. Les évals phase 5 chiffreront le taux de fuite.
