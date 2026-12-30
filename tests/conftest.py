"""Configuration pytest pour tests/.

Garantit qu'aucun test ne touche l'API Mistral ni une base reelle :
- une cle API factice est pose AVANT l'import de scripts/search.py (le module
  lit MISTRAL_API_KEY au niveau module, sans elle l'import planterait) ;
  load_dotenv() n'ecrase pas une variable deja presente, la vraie cle du .env
  n'est donc jamais chargee pendant les tests ;
- scripts/ n'est pas un package : on l'ajoute au sys.path pour importer
  search.py par son nom de module (comme le fait ask.py au runtime).
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("MISTRAL_API_KEY", "cle-factice-pour-tests-uniquement")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
