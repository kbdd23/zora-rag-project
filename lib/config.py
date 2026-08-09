"""Zora v3 — Constantes de configuracion.

Umbrales y paths compartidos por el orquestrador, SQLite, y los scripts."""

import json
from pathlib import Path

# ---- Version (leida de gemini-extension.json, fuente canonica) ----
_EXT_PATH = Path(__file__).resolve().parent.parent / "gemini-extension.json"
try:
    with open(_EXT_PATH, "r", encoding="utf-8") as _f:
        VERSION = json.load(_f).get("version", "0.0.0")
except (FileNotFoundError, json.JSONDecodeError, KeyError):
    VERSION = "0.0.0"

# ---- Umbrales de busqueda ----
# sqlite-vec usa distancia coseno (0=identico, 2=opuesto).
# Distancia < 0.6 equivale a similitud coseno > 0.4.
# Calibrado empiricamente: prompts moderadamente similares
# producen distancias ~0.3-0.5, prompts no relacionados ~0.9-1.2.
SIMILARITY_THRESHOLD = 0.4   # similitud coseno minima para mid-conversation trigger
SEARCH_TOP_K = 5                    # Resultados de SQLite por busqueda
MIND_TOP_K = 5                      # Resultados de mind por busqueda

# ---- Paths (relativos a Zora/lib/) ----
MIND_PY = "mind/mind.py"            # Archivo unico de Da7-Tech
ZORA_DB_PATH = "../data/zora.db"    # SQLite + sqlite-vec (reemplazo ChromaDB)
CHROMA_DATA_DIR = "../data/chroma_data"  # [DEPRECATED] Solo para compatibilidad temporal
MIND_DATA_DIR = "../data/.mind"     # mind crea .mind/ automaticamente en el project root

# ---- Sesion ----
# mind usa MIND_SESSION para trazabilidad. La seteamos desde los scripts
# usando el session_id que DeepSeek CLI inyecta en cada hook.
