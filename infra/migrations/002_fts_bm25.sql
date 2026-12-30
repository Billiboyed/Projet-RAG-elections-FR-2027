-- 002_fts_bm25.sql - Semaine 51 de 2026 (phase retrieval + génération)
-- Objectif : recherche plein texte BM25-like pour le retrieval hybride
-- (fusion avec le dense pgvector dans scripts/search.py, étape 1b).
--
-- Idempotent : rejouable sans erreur (IF NOT EXISTS / ADD COLUMN IF NOT EXISTS).
-- Prérequis : table `chunks` créée par scripts/ingest.py (001).
--
-- Hypothèse simplificatrice H16 : le suivi des migrations appliquées est
-- manuel (pas d'outil type Alembic ni table schema_migrations) ; la table
-- chunks reste créée par ingest.py.

-- Colonne tsvector générée : calculée et maintenue par PostgreSQL à partir de
-- `texte` (découpage + stemming français). Ne peut pas se désynchroniser de
-- la source, et se met à jour automatiquement lors des upserts d'ingestion.
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS tsv tsvector
  GENERATED ALWAYS AS (to_tsvector('french', texte)) STORED;

-- Index inversé (GIN) sur les lexèmes : équivalent d'un index BM25,
-- accès direct aux chunks contenant un mot donné.
CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON chunks USING GIN (tsv);
