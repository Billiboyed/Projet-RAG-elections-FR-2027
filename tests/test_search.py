"""Tests purs du retrieval hybride (scripts/search.py).

Aucun appel API Mistral ni base reelle :
- rrf() est une fonction pure (fusion sur les rangs, jamais les scores bruts) ;
- search_dense/search_bm25 sont testes avec un curseur psycopg2 factice
  (FakeCursor) qui enregistre le SQL et renvoie des lignes fixees.

Les smoke tests qui appellent l'API Mistral restent dans scripts/ (convention
projet) : ils ne sont JAMAIS dans tests/ car pytest les exécuterait.
"""

import pytest

from search import LIST_SIZE, RRF_K, TOP_K, rrf, search_bm25, search_dense


def chunk(i: int) -> dict:
    """Chunk factice minimal : rrf() n'utilise que la cle 'id'."""
    return {
        "id": i, "candidat": "candidat-test", "source": "f.pdf", "page": 1,
        "idx": 0, "score": 0.5, "texte": "texte", "extrait": "texte",
    }


class FakeCursor:
    """Curseur psycopg2 factice : enregistre le SQL, renvoie des lignes fixees."""

    def __init__(self, rows: list[tuple]):
        self.rows = rows
        self.executed: list[tuple[str, list]] = []

    def execute(self, sql: str, params: list) -> None:
        self.executed.append((sql, params))

    def fetchall(self) -> list[tuple]:
        return self.rows


# --- rrf() : fusion Reciprocal Rank Fusion -----------------------------------


def test_chunk_present_dans_les_deux_listes_ressort_en_tete():
    """Un chunk present dans dense ET bm25 cumule deux contributions RRF."""
    dense = [chunk(1), chunk(2), chunk(3)]
    bm25 = [chunk(3), chunk(4)]

    fused = rrf(dense, bm25)

    assert fused[0]["hit"]["id"] == 3
    assert set(fused[0]["sources"]) == {"dense", "bm25"}
    # id 3 : rang 2 en dense + rang 0 en bm25 -> 1/63 + 1/61
    assert fused[0]["rrf"] == pytest.approx(1 / 63 + 1 / 61)
    # id 1 (dense seul, rang 0) : 1/61, bien inferieur
    par_id = {f["hit"]["id"]: f for f in fused}
    assert par_id[1]["rrf"] == pytest.approx(1 / 61)
    assert par_id[1]["sources"] == ["dense"]
    assert fused[0]["rrf"] > par_id[1]["rrf"]


def test_ordre_des_rangs_respecte():
    """Meilleur rang = meilleur score RRF, dans chaque liste source."""
    dense = [chunk(1), chunk(2), chunk(3)]
    fused = rrf(dense, [])

    assert [f["hit"]["id"] for f in fused] == [1, 2, 3]
    scores = [f["rrf"] for f in fused]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] == pytest.approx(1 / (RRF_K + 1))
    assert scores[1] == pytest.approx(1 / (RRF_K + 2))

    bm25 = [chunk(7), chunk(8)]
    fused = rrf([], bm25)
    assert [f["hit"]["id"] for f in fused] == [7, 8]
    assert all(f["sources"] == ["bm25"] for f in fused)


def test_top_k_respecte():
    """top_k limite le nombre de resultats fusionnes."""
    dense = [chunk(i) for i in range(30)]

    assert len(rrf(dense, [], top_k=5)) == 5
    assert len(rrf(dense, [])) == TOP_K  # defaut
    # top_k superieur au nombre de chunks disponibles : tout est rendu
    assert len(rrf(dense, [], top_k=100)) == 30


def test_listes_vides_gerees_sans_erreur():
    """Listes vides : pas d'erreur, resultat vide ou partiel coherent."""
    assert rrf([], []) == []
    fused = rrf([chunk(1)], [])
    assert len(fused) == 1
    assert fused[0]["hit"]["id"] == 1
    fused = rrf([], [chunk(2)])
    assert len(fused) == 1
    assert fused[0]["sources"] == ["bm25"]


def test_constantes_coherentes():
    """Constantes du module : conventions RRF du projet."""
    assert RRF_K == 60
    assert LIST_SIZE == 20
    assert TOP_K == 8


# --- search_dense / search_bm25 : mapping lignes -> dicts (curseur factice) ---


ROW = (1, "marine-le-pen", "Marine-Le-Pen-Programme.pdf", 24, 12, 0.91,
       "texte complet du chunk")


def test_search_dense_mappe_les_lignes_sans_filtre():
    cur = FakeCursor([ROW])
    res = search_dense(cur, [0.1, 0.2], None)

    assert len(res) == 1
    r = res[0]
    assert r["id"] == 1
    assert r["candidat"] == "marine-le-pen"
    assert r["page"] == 24
    assert r["idx"] == 12
    assert r["score"] == 0.91
    assert r["texte"] == "texte complet du chunk"
    assert r["extrait"] == "texte complet du chunk"[:120]

    sql, params = cur.executed[0]
    assert "ORDER BY embedding <=>" in sql  # operateur de l'index HNSW
    assert "WHERE" not in sql  # pas de filtre candidat
    assert params[-1] == LIST_SIZE  # LIMIT


def test_search_dense_ajoute_le_filtre_candidat():
    cur = FakeCursor([ROW])
    search_dense(cur, [0.1, 0.2], "marine-le-pen")

    sql, params = cur.executed[0]
    assert "WHERE candidat = %s" in sql
    assert "marine-le-pen" in params


def test_search_bm25_mappe_les_lignes_et_utilise_tsv():
    cur = FakeCursor([ROW])
    res = search_bm25(cur, "énergie nucléaire", None)

    assert len(res) == 1
    assert res[0]["id"] == 1
    assert res[0]["extrait"] == "texte complet du chunk"[:120]

    sql, params = cur.executed[0]
    assert "websearch_to_tsquery('french', %s)" in sql
    assert "tsv @@ q" in sql  # colonne tsv + index GIN (migration 002)
    assert "ts_rank" in sql
    assert params[0] == "énergie nucléaire"
    assert params[-1] == LIST_SIZE


def test_search_bm25_ajoute_le_filtre_candidat():
    cur = FakeCursor([ROW])
    search_bm25(cur, "retraite", "marine-le-pen")

    sql, params = cur.executed[0]
    assert "AND candidat = %s" in sql
    assert "marine-le-pen" in params
