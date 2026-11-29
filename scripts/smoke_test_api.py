"""Test de bout en bout de la connexion API Mistral.

Vérifie que le .env est chargé et que les deux briques externes répondent :
- le LLM (génération de texte)
- les embeddings (vectorisation)

Usage : activer le venv puis lancer depuis la racine du repo :
    python scripts/smoke_test_api.py

Aucune donnée sensible dans ce fichier : la clé vient du .env (ignoré par git).
"""

from pathlib import Path

from dotenv import load_dotenv

# Le .env est à la racine du repo, pas dans scripts/ : on le pointe explicitement.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from llama_index.llms.mistralai import MistralAI
from llama_index.embeddings.mistralai import MistralAIEmbedding

# 1. Test LLM
llm = MistralAI(model="mistral-small-latest")
reponse = llm.complete("Dis bonjour en une phrase.")
print("LLM OK :", reponse)

# 2. Test embeddings
embedder = MistralAIEmbedding(model="mistral-embed")
vecteur = embedder.get_text_embedding("pouvoir d'achat")
print("EMBEDDING OK : vecteur de dimension", len(vecteur))
