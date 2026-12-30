---
name: conventions-projet-rag
description: Conventions obligatoires du projet RAG élections FR 2027 : environnement (venv, Postgres, API Mistral), sécurité (.env), Git (branches, fusion), tests (pytest vs smoke tests). Charger ce skill au début de toute session de travail sur ce repo.
user-invocable: true
---

# Conventions du projet RAG élections FR 2027

Applique ces règles dans toute session de travail sur ce repo. En cas de doute, demande plutôt que de deviner.

## Environnement

- Python : venv `.venv` (Python 3.13) à la racine ; à activer dans chaque terminal (`.venv\Scripts\activate`). Dans VS Code, l'interpréteur `.venv` est déjà sélectionné.
- PostgreSQL + pgvector (conteneur `rag-elections-postgres`) :
  `docker compose -f infra/docker-compose.yml --env-file .env up -d`
  Le `--env-file .env` est obligatoire (le `.env` est à la racine, pas dans `infra/`). Vérifier avec `docker ps` que le conteneur est `Up`.
- Terminal neuf avant toute commande DB si des variables `POSTGRES_*` de session peuvent traîner (le shell prime sur le `.env`).
- Après un pull ou changement de dépendances : `pip install -r requirements.txt`.

## Sécurité (règle absolue)

- Clé API Mistral et identifiants DB uniquement via le `.env` (jamais en dur, jamais commité, jamais côté client). `.env` est ignoré par git, `.env.example` est versionné.
- Jamais d'appel à l'API Mistral depuis du code client : toujours via un script/backend serveur.
- Valeurs du `.env` alphanumériques simples (l'interpolation Compose réécrit les caractères spéciaux).

## Git

- `main` reste toujours fonctionnelle : jamais de commit direct dessus.
- Une branche par tâche : `feat/<sujet>` ou `fix/<sujet>`, créée depuis un `main` à jour (`git switch -c feat/...`).
- Commits petits et atomiques, message au présent avec le pourquoi.
- Fusion vers `main` uniquement si : pytest vert + vérification manuelle rapide (`python scripts/ask.py "..."`) + `git status` propre.
- Smoke tests (qui appellent l'API Mistral payante) dans `scripts/`, JAMAIS dans `tests/` (pytest les exécuterait).

## Architecture et docs

- Docs-as-code dans `docs/architecture/` : un document numéroté par sujet, schémas en Mermaid uniquement, 5-10 lignes d'explication max sous chaque schéma, sommaire dans `docs/architecture/README.md`.
- Toute hypothèse simplificatrice MVP est numérotée (H1, H2...) avec son déclencheur de révision. Numérotation continue, cf. `03-ingestion.md` et `04-retrieval-generation.md`.
- Thématiques officielles du MVP et leurs slugs : `docs/thematiques.md`. Sécurité et immigration sont hors périmètre.
- Fichiers de données : `data/raw/`, convention de nommage `<Prenom>-<Nom>-<Type>.pdf` (ASCII sans accents), documentés dans `data/raw/README.md`.

## En fin de session

Lister pour l'utilisateur : (1) le travail réellement réalisé, (2) les commandes exécutées et leurs résultats, (3) les notions découvertes et pièges rencontrés (à consigner dans le journal d'apprentissages côté Vibe Work), (4) les observations à garder pour la phase d'évaluation.
