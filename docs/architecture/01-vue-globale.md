# 01 - Vue d'ensemble de l'architecture

> Statut : V1 (semaine 48 de 2026). Sera enrichie aux phases ingestion, retrieval et scraping.

## Schéma

```mermaid
flowchart TB
    subgraph SOURCES["data/raw (PDF programmes, versionnés dans git)"]
        PDF["14 PDF\n8 programmes 2022 +\n5 déclarations"]
    end

    subgraph LLAMA["LlamaIndex (librairie Python, dans notre code)"]
        direction TB
        READER["Reader / Parser\nextrait le texte des PDF"]
        CHUNK["Chunker\ndécoupe par section\nthématique + métadonnées"]
        RETR["Retriever hybride\nembeddings (dense) + BM25\n+ filtres candidat/thématique"]
        SYNTH["Synthétiseur\nréponse avec\ncitations obligatoires"]
    end

    subgraph MISTRAL["API Mistral (cloud, clé via .env côté serveur)"]
        EMB["Embeddings\ntexte → vecteur"]
        LLM["LLM\ngénération de texte"]
    end

    subgraph DB["PostgreSQL + pgvector (Docker, local)"]
        PG[("Chunks : texte +\nvecteur + métadonnées")]
    end

    USER(("Utilisateur\nquestion thématique"))

    PDF --> READER --> CHUNK
    CHUNK -- "texte du chunk" --> EMB
    EMB -- "vecteur" --> CHUNK
    CHUNK -- "chunk + vecteur + métadonnées" --> PG
    USER -- "question" --> RETR
    RETR -- "question vectorisée" --> EMB
    EMB -- "vecteur requête" --> RETR
    RETR -- "recherche similarité + BM25\n+ filtres" --> PG
    PG -- "top-k chunks" --> RETR
    RETR -- "chunks + question" --> SYNTH
    SYNTH -- "prompt : question + contextes" --> LLM
    LLM -- "synthèse + citations" --> SYNTH
    SYNTH -- "réponse sourcée" --> USER

    style SOURCES fill:#e8f4e8
    style LLAMA fill:#e8f0fb
    style MISTRAL fill:#fde8e8
    style DB fill:#fff5e0
```

## Rôle de chaque brique (synthèse)

- **LlamaIndex (notre code)** : chef d'orchestre. Ne stocke ni ne génère rien ; structure le pipeline, transporte les métadonnées jusqu'aux citations, appelle Mistral et Postgres au bon moment.
- **API Mistral (cloud)** : deux fonctions distinctes. *Embeddings* : texte → vecteur capturant le sens. *LLM* : rédige la synthèse à partir des chunks fournis. Clé API uniquement côté serveur (`.env`), jamais dans le client.
- **PostgreSQL + pgvector (Docker, local)** : mémoire du système. Une seule brique pour texte (SQL), vecteurs (extension pgvector) et métadonnées (candidat, source, date, thématique).
- **data/raw** : corpus figé et versionné (programmes 2022), sources tracées dans `data/raw/README.md`.

## Les deux flux

1. **Ingestion** (une fois + à chaque mise à jour) : PDF → parsing → chunking thématique → embedding via Mistral → stockage dans Postgres.
2. **Requête** (à chaque question) : question → embedding → recherche hybride dans Postgres (similarité + BM25 + filtres) → top-k chunks → prompt → LLM Mistral → synthèse avec citations.

## Principes directeurs

- Mistral ne voit jamais les documents en entier, seulement des chunks à la demande.
- Postgres ne « comprend » rien : il mesure des distances entre vecteurs.
- Toute l'intelligence de coordination est dans notre code LlamaIndex : visible, versionnable, auditable.
