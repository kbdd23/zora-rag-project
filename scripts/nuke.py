"""Nuke: resetea todas las bases de datos de Zora a 0.

Elimina .mind/, zora.db, y cualquier dato generado en runtime.
Util para empezar de 0 sin desinstalar la extension.

Uso: python3 scripts/nuke.py [--yes]
"""

import sys
import shutil
from pathlib import Path

# Directorio Zora/
ZORA_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ZORA_DIR / "data"


def nuke(skip_confirm=False):
    targets = []

    # .mind global (~/.mind/) — donde el orquestrador guarda el grafo (Path.home())
    global_mind = Path.home() / ".mind"
    if global_mind.exists():
        targets.append(global_mind)

    # zora.db (SQLite + sqlite-vec) dentro de Zora/data/
    zora_db = (DATA_DIR / "zora.db").resolve()
    if zora_db.exists():
        targets.append(zora_db)

    # .mind/ dentro del proyecto (legado o copias viejas)
    project_root = ZORA_DIR.parent.parent  # 03_Zora/
    mind_in_project = project_root / ".mind"
    if mind_in_project.exists():
        targets.append(mind_in_project)

    # .mind/ dentro de Zora/data/ (legado)
    mind_in_data = DATA_DIR / ".mind"
    if mind_in_data.exists():
        targets.append(mind_in_data)

    if not targets:
        print("Nada que limpiar. Las bases de datos ya estan vacias.")
        return

    print("Se eliminaran los siguientes directorios:")
    for t in targets:
        print(f"  - {t}")

    if not skip_confirm:
        try:
            confirm = input("\nConfirmar? [s/N]: ").strip().lower()
        except EOFError:
            print("No se pudo leer entrada. Usa --yes para omitir la confirmacion.")
            return
        if confirm != "s":
            print("Cancelado.")
            return

    for t in targets:
        try:
            shutil.rmtree(t)
            print(f"Eliminado: {t}")
        except Exception as e:
            print(f"Error al eliminar {t}: {e}", file=sys.stderr)

    print("\nZora reseteada. La proxima sesion comenzara desde 0.")


if __name__ == "__main__":
    skip = "--yes" in sys.argv or "-y" in sys.argv
    nuke(skip_confirm=skip)
