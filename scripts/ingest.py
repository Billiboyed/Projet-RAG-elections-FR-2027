"""Pipeline d'ingestion : PDF de data/raw -> chunks -> embeddings Mistral -> pgvector.

Usage (depuis la racine du repo, venv active, Postgres up) :
    python scripts/ingest.py            # ingestion complete
    python scripts/ingest.py --check    # verification nearest-neighbor seulement

Prerequis : pypdf>=6.1.3,<7 (borne alignee sur llama-index-readers-file, cf. requirements.txt)

Conventions projet :
- Clé API et identifiants DB lus depuis .env (jamais en dur, jamais cote client).
- Les embeddings passent par l'API Mistral depuis ce script serveur uniquement.
- Convention noms fichiers : data/raw/<Prenom>-<Nom>-<Type>.pdf (ASCII sans accents).

Hypotheses simplificatrices MVP (detail et declencheurs de revision dans
docs/architecture/03-ingestion.md, section H1-H10) :
- H1 : chunking par heuristique mot=token (pas de vrai tokenizer).
- H2 : 800 tokens / overlap 100 fixes pour tous les documents.
- H3/H4 : extraction pypdf ordre lineaire, nettoyage minimal : recollage des
  coupures de fin de ligne uniquement (autres artefacts acceptes, ex. mots glues).
- H5 : slug candidat derive du nom de fichier (pas de table de reference).
- H8 : ingestion totale (idempotente par upsert, pas d'incremental).
"""

import argparse
import os
import re
import sys
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

load_dotenv()  # lit le .env a la racine du repo

# --- Parametres chunking (a documenter dans docs/thematiques ou docs/ingestion) ---
CHUNK_SIZE = 800      # ~tokens par chunk
CHUNK_OVERLAP = 100   # recouvrement entre chunks consecutifs
EMBED_DIM = 1024      # mistral-embed

MISTRAL_API_KEY = os.environ["MISTRAL_API_KEY"]  # echec rapide si absente
DB_PARAMS = {
    "host": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
    "port": int(os.environ.get("POSTGRES_PORT", "5432")),
    "dbname": os.environ.get("POSTGRES_DB", "rag_elections"),
    "user": os.environ.get("POSTGRES_USER"),
    "password": os.environ.get("POSTGRES_PASSWORD"),
}

DDL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS chunks (
    id          BIGSERIAL PRIMARY KEY,
    candidat    TEXT NOT NULL,          -- slug candidat, ex. "marine-le-pen"
    source_file TEXT NOT NULL,          -- nom du fichier PDF d'origine
    page_start  INT,
    page_end    INT,
    chunk_index INT NOT NULL,           -- position du chunk dans le document
    texte       TEXT NOT NULL,
    embedding   vector(1024) NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT now(),
    UNIQUE (source_file, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_chunks_candidat ON chunks (candidat);
-- Index ANN : a creer APRES les premiers inserts pour de meilleures listes.
CREATE INDEX IF NOT EXISTS idx_chunks_embedding
    ON chunks USING hnsw (embedding vector_cosine_ops);
"""


def extract_pdf_text(pdf_path: Path) -> list[tuple[int, str]]:
    """Retourne [(num_page_1based, texte)]."""
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        texte = page.extract_text() or ""
        # Nettoyage coupures de fin de ligne, les deux formes produites par pypdf :
        # "po- liticiens" et "béné - fice" -> "politiciens", "bénéfice".
        # Revisé si des tirets d'incise legitimes ("mot - mot") sont mal recollés
        # (H3/H4 : nettoyage minimal, cf. docs/architecture/03-ingestion.md).
        texte = re.sub(r"(\w)\s?-\s+(?=\w)", r"\1", texte)
        if texte.strip():
            pages.append((i, texte))
    return pages


def chunk_pages(pages: list[tuple[int, str]]) -> list[dict]:
    """Decoupe le texte en chunks de ~CHUNK_SIZE tokens avec overlap.

    Heuristique simple mot=token, suffisante pour un MVP ; a remplacer par un
    tokenizer (ex. SentenceSplitter LlamaIndex) si besoin.
    """
    words = []
    for num, texte in pages:
        for mot in texte.split():
            words.append((num, mot))

    chunks = []
    start = 0
    step = CHUNK_SIZE - CHUNK_OVERLAP
    while start < len(words):
        window = words[start : start + CHUNK_SIZE]
        chunks.append(
            {
                "page_start": window[0][0],
                "page_end": window[-1][0],
                "texte": " ".join(mot for _, mot in window),
            }
        )
        if start + CHUNK_SIZE >= len(words):
            break
        start += step
    return chunks


def embed(texts: list[str]) -> list[list[float]]:
    """Embeddings via l'API Mistral (llama-index, meme generation que le reste du projet)."""
    from llama_index.embeddings.mistralai import MistralAIEmbedding

    model = MistralAIEmbedding(model_name="mistral-embed", api_key=MISTRAL_API_KEY)
    return list(model.get_text_embedding_batch(texts, show_progress=True))


def ingest_file(conn, pdf_path: Path) -> int:
    candidat = re.sub(r"-(programme|patrimoine|declaration).*", "", pdf_path.stem, flags=re.IGNORECASE).lower()
    print(f"[ingest] {pdf_path.name} -> candidat='{candidat}'")
    pages = extract_pdf_text(pdf_path)
    if not pages:
        print(f"[WARN] Aucun texte extrait de {pdf_path.name}")
        return 0
    chunks = chunk_pages(pages)
    embeddings = embed([c["texte"] for c in chunks])

    with conn.cursor() as cur:
        for i, (chunk, emb) in enumerate(zip(chunks, embeddings)):
            cur.execute(
                """INSERT INTO chunks (candidat, source_file, page_start, page_end,
                                        chunk_index, texte, embedding)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (source_file, chunk_index)
                   DO UPDATE SET candidat = EXCLUDED.candidat,
                                 texte = EXCLUDED.texte,
                                 embedding = EXCLUDED.embedding""",
                (
                    candidat,
                    pdf_path.name,
                    chunk["page_start"],
                    chunk["page_end"],
                    i,
                    chunk["texte"],
                    emb,
                ),
            )
    return len(chunks)


def nearest_neighbor_check(conn) -> None:
    """Sanity check : le plus proche voisin d'un chunk doit etre coherent."""
    with conn.cursor() as cur:
        cur.execute("SELECT texte FROM chunks LIMIT 1")
        row = cur.fetchone()
        if not row:
            print("[check] Table vide, rien a verifier.")
            return
        probe = row[0][:200]
        emb = embed([probe])[0]
        cur.execute(
            """SELECT candidat, source_file, chunk_index,
                      1 - (embedding <=> %s::vector) AS score
               FROM chunks ORDER BY embedding <=> %s::vector LIMIT 3""",
            (emb, emb),
        )
        print(f"[check] Sonde : {probe!r}")
        for candidat, source, idx, score in cur.fetchall():
            print(f"  voisin: {candidat} / {source} / chunk {idx} / cosinus={score:.3f}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="verification seulement")
    args = parser.parse_args()

    data_dir = Path("data/raw")
    pdfs = sorted(data_dir.glob("*.pdf"))
    if not pdfs:
        sys.exit(f"Aucun PDF trouve dans {data_dir}")

    conn = psycopg2.connect(**DB_PARAMS)
    try:
        with conn.cursor() as cur:
            cur.execute(DDL)
        conn.commit()

        if args.check:
            nearest_neighbor_check(conn)
            return

        total = 0
        for pdf in pdfs:
            total += ingest_file(conn, pdf)
            conn.commit()
        print(f"[ingest] Termine : {total} chunks upserts.")

        nearest_neighbor_check(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
