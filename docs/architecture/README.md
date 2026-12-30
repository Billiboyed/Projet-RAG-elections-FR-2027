# Dossier d'architecture

Documentation d'architecture du projet RAG Élections FR 2027, construite au fil de l'avancement (docs-as-code : la doc vit et est versionnée avec le code).

## Sommaire

| Document | Contenu | Statut |
|---|---|---|
| [01-vue-globale.md](01-vue-globale.md) | Vue d'ensemble : briques, flux ingestion et requête | ✅ V1 |
| [02-securite.md](02-securite.md) | Sécurité et data privacy : clé API, .env, périmètre des données | 🚧 À venir |
| [03-ingestion.md](03-ingestion.md) | Pipeline d'ingestion : extraction, chunking, embeddings, pgvector, hypothèses MVP | ✅ V1 |
| [04-retrieval-generation.md](04-retrieval-generation.md) | Retrieval hybride (dense + BM25, fusion RRF) et génération avec citations : search.py, ask.py, hypothèses H11-H15 | ✅ V2 |

## Règles du dossier

- Un document = un sujet, numéroté dans l'ordre d'apparition.
- Chaque schéma est accompagné d'explications très synthétiques (5-10 lignes max).
- Schémas en Mermaid uniquement (diffable, rendu natif GitHub).
- Mis à jour au fil des phases du plan MVP ; toute évolution d'architecture passe par un commit avec un message explicite.
