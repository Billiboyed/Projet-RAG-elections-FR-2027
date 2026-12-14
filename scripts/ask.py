"""Retrieval dense : question -> embedding Mistral -> plus proches chunks pgvector.

Usage (depuis la racine du repo, venv active, Postgres up) :
    python scripts/ask.py "que propose Marine Le Pen sur l'energie ?"
    python scripts/ask.py "..." --candidat marine-le-pen --k 5

Conventions projet :
- Cle API et identifiants DB lus depuis .env (jamais en dur, jamais cote client).
- Embedding de la question via l'API Mistral, depuis ce script serveur uniquement.
- Meme modele mistral-embed que l'ingestion : les deux vecteurs compares
  doivent vivre dans le meme espace (regle 1 du retrieval dense).

Hypotheses MVP (detail dans docs/architecture/03-ingestion.md, H1-H10) :
- Retrieval dense uniquement (pas de BM25 ni reranking pour l'instant).
- k fixe (defaut 5), filtre candidat optionnel (slugs propres depuis H5).
"""

import argparse
import os

import psycopg2
from dotenv import load_dotenv
from llama_index.embeddings.mistralai import MistralAIEmbedding
from llama_index.llms.mistralai import MistralAI

load_dotenv()  # lit le .env a la racine du repo

MISTRAL_API_KEY = os.environ["MISTRAL_API_KEY"]  # echec rapide si absente
DB_PARAMS = {
    "host": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
    "port": int(os.environ.get("POSTGRES_PORT", "5432")),
    "dbname": os.environ.get("POSTGRES_DB", "rag_elections"),
    "user": os.environ.get("POSTGRES_USER"),
    "password": os.environ.get("POSTGRES_PASSWORD"),
}


# --- Bloc 2 : embedding de la question ---------------------------------------

def embed_question(question: str) -> list:
    """Embedding dense de la question utilisateur (mistral-embed, 1024d)."""
    model = MistralAIEmbedding(model_name="mistral-embed", api_key=MISTRAL_API_KEY)
    return model.get_text_embedding(question)


# --- Bloc 3 : retrieval dense dans pgvector -----------------------------------

def retrieve(conn, question: str, k: int = 5, candidat: str | None = None) -> list[dict]:
    """Top-k chunks les plus proches de la question (distance cosinus <=>).

    Regles pgvector :
    - l'operateur de la requete doit correspondre a l'operateur de l'index
      (HNSW vector_cosine_ops) sinon pas d'index scan ;
    - le score affiche est 1 - distance cosinus (0 = orthogonaux, 1 = identiques).
    """
    vec = "[" + ",".join(str(x) for x in embed_question(question)) + "]"
    query = """
        SELECT candidat, source_file, page_start, page_end, chunk_index,
               1 - (embedding <=> %s::vector) AS score, texte
        FROM chunks
    """
    params = [vec]
    if candidat:
        query += " WHERE candidat = %s"
        params.append(candidat)
    query += " ORDER BY embedding <=> %s::vector LIMIT %s"
    params += [vec, k]

    with conn.cursor() as cur:
        cur.execute(query, params)
        return [
            {"candidat": r[0], "source": r[1], "pages": (r[2], r[3]),
             "chunk": r[4], "score": r[5], "texte": r[6]}
            for r in cur.fetchall()
        ]


# --- Bloc 5 : génération avec citations ---------------------------------------

SYSTEM_PROMPT = (
    "Tu es un assistant qui répond STRICTEMENT à partir des extraits de documents "
    "fournis dans le message utilisateur. Règles :\n"
    "1. Réponds uniquement avec les informations présentes dans les extraits.\n"
    "2. Cite systématiquement tes sources avec les numéros d'extrait, ex. [1] ou [2][3].\n"
    "3. Si les extraits ne contiennent pas la réponse, écris exactement : "
    "\"Information absente des documents fournis.\" puis propose de reformuler.\n"
    "4. Ne paraphrase jamais au-delà des extraits, n'ajoute aucune connaissance externe."
)


def build_context(results: list[dict]) -> str:
    """Assemble les chunks en contexte numéroté citable par le LLM."""
    parts = []
    for i, r in enumerate(results, 1):
        parts.append(
            f"[{i}] ({r['source']}, p.{r['pages'][0]}-{r['pages'][1]})\n{r['texte']}"
        )
    return "\n\n".join(parts)


def generate_answer(question: str, results: list[dict]) -> str:
    """Réponse du LLM citant les chunks fournis (mistral-small-latest)."""
    llm = MistralAI(model="mistral-small-latest", api_key=MISTRAL_API_KEY)
    context = build_context(results)
    user_msg = f"Question : {question}\n\nExtraits :\n{context}"
    return llm.complete(f"{SYSTEM_PROMPT}\n\n{user_msg}").text


# --- Bloc 4 : CLI -------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Retrieval dense : question -> top-k chunks pgvector.")
    parser.add_argument("question", help="la question posee (entre guillemets)")
    parser.add_argument("--k", type=int, default=5,
                        help="nombre de chunks (defaut 5, a calibrer par les evals phase 5)")
    parser.add_argument("--candidat", default=None,
                        help="filtre sur le slug candidat, ex. marine-le-pen")
    parser.add_argument("--generer", action="store_true",
                        help="genere une reponse LLM citant les chunks (mistral-small-latest)")
    args = parser.parse_args()

    conn = psycopg2.connect(**DB_PARAMS)
    try:
        results = retrieve(conn, args.question, k=args.k, candidat=args.candidat)
    finally:
        conn.close()  # garanti meme si la requete echoue

    if not results:
        print("Aucun chunk trouve.")
        return
    for i, r in enumerate(results, 1):
        print(f"[{i}] score={r['score']:.3f} | {r['candidat']} | "
              f"{r['source']} p.{r['pages'][0]}-{r['pages'][1]}")
        print(f"    {r['texte'][:200]}\n")

    if args.generer:
        print("=" * 60)
        print("REPONSE :\n")
        print(generate_answer(args.question, results))


if __name__ == "__main__":
    main()