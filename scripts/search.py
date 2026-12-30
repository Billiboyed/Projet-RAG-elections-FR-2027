"""Retrieval hybride : dense pgvector + BM25 (plein texte PostgreSQL), fusion RRF.

Usage (depuis la racine du repo, venv active, Postgres up) :
    python scripts/search.py "votre question"
    python scripts/search.py "âge de départ à la retraite" --candidat marine-le-pen

Phase 3 (retrieval + generation), semaine 51 de 2026.

Conventions projet :
- Clé API et identifiants DB lus depuis .env (jamais en dur, jamais cote client).
- L'embedding de la requete passe par l'API Mistral depuis ce script serveur uniquement.

Principe RRF (Reciprocal Rank Fusion) : score(chunk) = somme sur les deux listes
de 1 / (k + rang), k=60 par convention. On ne melange jamais les scores bruts
(cosinus et ts_rank n'ont pas la meme echelle), seulement les rangs.

Hypotheses simplificatrices MVP (numeration continue, cf. docs/architecture/
03-ingestion.md et 04-retrieval-generation.md) :
- k RRF fixe a 60, pas de reglage de poids dense/bm25.
- Pas de filtre par thematique (H6 : metadata absente de la table chunks).
- Corpus reduit (H17 : scans PDF non extraits) : resultats a reevaluer
  apres enrichissement du corpus.
"""

import argparse
import os
import sys

import psycopg2
from dotenv import load_dotenv

load_dotenv()

MISTRAL_API_KEY = os.environ["MISTRAL_API_KEY"]
DB_PARAMS = {
    "host": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
    "port": int(os.environ.get("POSTGRES_PORT", "5432")),
    "dbname": os.environ.get("POSTGRES_DB", "rag_elections"),
    "user": os.environ.get("POSTGRES_USER"),
    "password": os.environ.get("POSTGRES_PASSWORD"),
}

RRF_K = 60        # constante RRF (convention littee)
LIST_SIZE = 20    # taille de chaque liste source (dense, bm25)
TOP_K = 8         # resultats fusionnes affiches


def embed_query(text: str) -> list[float]:
    """Embedding de la requete via l'API Mistral (script serveur uniquement)."""
    from llama_index.embeddings.mistralai import MistralAIEmbedding

    model = MistralAIEmbedding(model_name="mistral-embed", api_key=MISTRAL_API_KEY)
    return model.get_text_embedding(text)


def search_dense(cur, query_vec: list[float], candidat: str | None) -> list[dict]:
    """Recherche vectorielle pgvector (distance cosinus, index HNSW)."""
    sql = """SELECT id, candidat, source_file, page_start, chunk_index,
                    1 - (embedding <=> %s::vector) AS score, texte
             FROM chunks"""
    params: list = [query_vec]
    if candidat:
        sql += " WHERE candidat = %s"
        params.append(candidat)
    sql += " ORDER BY embedding <=> %s::vector LIMIT %s"
    params += [query_vec, LIST_SIZE]
    cur.execute(sql, params)
    return [
        {"id": r[0], "candidat": r[1], "source": r[2], "page": r[3], "idx": r[4],
         "score": r[5], "texte": r[6], "extrait": r[6][:120]}
        for r in cur.fetchall()
    ]


def search_bm25(cur, query: str, candidat: str | None) -> list[dict]:
    """Recherche plein texte PostgreSQL (tsvector + GIN, scoring ts_rank)."""
    sql = """SELECT id, candidat, source_file, page_start, chunk_index,
                    ts_rank(tsv, q) AS score, texte
             FROM chunks, websearch_to_tsquery('french', %s) AS q
             WHERE tsv @@ q"""
    params: list = [query]
    if candidat:
        sql += " AND candidat = %s"
        params.append(candidat)
    sql += " ORDER BY score DESC LIMIT %s"
    params.append(LIST_SIZE)
    cur.execute(sql, params)
    return [
        {"id": r[0], "candidat": r[1], "source": r[2], "page": r[3], "idx": r[4],
         "score": r[5], "texte": r[6], "extrait": r[6][:120]}
        for r in cur.fetchall()
    ]


def rrf(dense: list[dict], bm25: list[dict], top_k: int = TOP_K) -> list[dict]:
    """Fusion Reciprocal Rank Fusion sur les rangs (jamais les scores bruts)."""
    scores: dict[int, dict] = {}
    for name, results in (("dense", dense), ("bm25", bm25)):
        for rank, r in enumerate(results):
            scores.setdefault(r["id"], {"hit": r, "rrf": 0.0, "sources": []})
            scores[r["id"]]["rrf"] += 1 / (RRF_K + rank + 1)
            scores[r["id"]]["sources"].append(name)
    fused = sorted(scores.values(), key=lambda x: x["rrf"], reverse=True)
    return fused[:top_k]


def main() -> None:
    # Console Windows souvent en cp1252 : forcer UTF-8 sinon UnicodeEncodeError
    # sur les extraits contenant des caracteres hors cp1252 (ex. fleche →).
    sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Retrieval hybride dense + BM25 (fusion RRF)")
    parser.add_argument("query", help="question / requete utilisateur")
    parser.add_argument("--candidat", default=None, help="filtre slug candidat, ex. marine-le-pen")
    args = parser.parse_args()

    query_vec = embed_query(args.query)

    conn = psycopg2.connect(**DB_PARAMS)
    try:
        with conn.cursor() as cur:
            dense = search_dense(cur, query_vec, args.candidat)
            bm25 = search_bm25(cur, args.query, args.candidat)
    finally:
        conn.close()

    fused = rrf(dense, bm25)

    print(f"[search] requete: {args.query!r}  candidat: {args.candidat or 'tous'}")
    print(f"[search] dense: {len(dense)} hits, bm25: {len(bm25)} hits\n")
    for r in fused:
        h = r["hit"]
        print(f"[{r['rrf']:.4f}] {h['candidat']} / {h['source']} p.{h['page']} chunk {h['idx']}  ({'+'.join(r['sources'])})")
        print(f"        {h['extrait']}\n")


if __name__ == "__main__":
    main()
