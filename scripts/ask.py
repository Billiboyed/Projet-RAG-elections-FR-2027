"""Retrieval hybride + generation avec citations : question -> RRF -> reponse LLM.

Usage (depuis la racine du repo, venv active, Postgres up) :
    python scripts/ask.py "que propose Marine Le Pen sur l'energie ?"
    python scripts/ask.py "..." --candidat marine-le-pen --k 5 --generer

Conventions projet :
- Cle API et identifiants DB lus depuis .env (jamais en dur, jamais cote client).
- Embedding de la question et generation via l'API Mistral, depuis ce script
  serveur uniquement.
- Meme modele mistral-embed que l'ingestion : les deux vecteurs compares
  doivent vivre dans le meme espace (regle 1 du retrieval dense).

Hypotheses MVP (detail dans docs/architecture/03-ingestion.md et
04-retrieval-generation.md, H1-H17) :
- Retrieval HYBRIDE dense + BM25 fusionnes par RRF (semaine 51 de 2026,
  implementation dans scripts/search.py, reutilisee ici).
- k fixe (defaut 5), filtre candidat optionnel (slugs propres depuis H5).
"""

import argparse
import os
import sys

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
    """Top-k chunks par retrieval HYBRIDE : dense pgvector + BM25, fusion RRF.

    Reutilise scripts/search.py (meme repertoire, import au runtime).
    Le "score" expose est le score RRF (somme de 1/(60+rang), sans unite) :
    ce n'est plus un cosinus, seul l'ordre compte.

    Regles pgvector :
    - l'operateur de la requete doit correspondre a l'operateur de l'index
      (HNSW vector_cosine_ops) sinon pas d'index scan.

    Limite MVP : page_end non remontee par search.py, la citation affiche
    la page de debut du chunk uniquement.
    """
    from search import search_dense, search_bm25, rrf, LIST_SIZE  # noqa: F401

    vec = embed_question(question)
    with conn.cursor() as cur:
        dense = search_dense(cur, vec, candidat)
        bm25 = search_bm25(cur, question, candidat)
    fused = rrf(dense, bm25, top_k=k)

    return [
        {
            "candidat": f["hit"]["candidat"],
            "source": f["hit"]["source"],
            "pages": (f["hit"]["page"], f["hit"]["page"]),
            "chunk": f["hit"]["idx"],
            "score": f["rrf"],
            "texte": f["hit"]["texte"],
            "via": "+".join(f["sources"]),
        }
        for f in fused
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
    # Console Windows souvent en cp1252 : forcer UTF-8 sinon UnicodeEncodeError
    # sur les extraits contenant des caracteres hors cp1252 (ex. fleche →).
    sys.stdout.reconfigure(encoding="utf-8")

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
        print(f"[{i}] rrf={r['score']:.4f} | {r['candidat']} | {r['via']} | "
              f"{r['source']} p.{r['pages'][0]}")
        print(f"    {r['texte'][:200]}\n")

    if args.generer:
        print("=" * 60)
        print("REPONSE :\n")
        print(generate_answer(args.question, results))


if __name__ == "__main__":
    main()