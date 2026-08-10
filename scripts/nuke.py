"""Nuke: resetea todas las bases de datos de Zora a 0.

Elimina .mind/, zora.db, y cualquier dato generado en runtime.
Util para empezar de 0 sin desinstalar la extension.

Uso: python3 scripts/nuke.py [--yes]
"""

import os
import sys
import shutil
from pathlib import Path

# Directorio Zora/
ZORA_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ZORA_DIR / "data"


def _kill_transformer_zombie():
    """Mata cualquier proceso transformer residual que haya quedado corriendo."""
    import subprocess
    import time
    try:
        result = subprocess.run(
            ["pgrep", "-f", "scripts/transformer"],
            capture_output=True, text=True
        )
        pids = result.stdout.strip().split()
        if pids:
            for pid in pids:
                try:
                    os.kill(int(pid), 15)  # SIGTERM
                except (OSError, ProcessLookupError):
                    pass
            time.sleep(0.5)
            for pid in pids:
                try:
                    os.kill(int(pid), 9)   # SIGKILL
                except (OSError, ProcessLookupError):
                    pass
            print(f"Proceso(s) transformer eliminado(s): {', '.join(pids)}")
    except (FileNotFoundError, subprocess.SubprocessError):
        pass  # pgrep no disponible o transformer ya muerto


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
    # WAL/SHM residuales de SQLite
    for suffix in ("-wal", "-shm"):
        wal = Path(str(zora_db) + suffix)
        if wal.exists():
            targets.append(wal)

    # .mind/ dentro del proyecto (legado o copias viejas)
    project_root = ZORA_DIR.parent.parent  # 03_Zora/
    mind_in_project = project_root / ".mind"
    if mind_in_project.exists():
        targets.append(mind_in_project)

    # .mind/ dentro de Zora/data/ (legado)
    mind_in_data = DATA_DIR / ".mind"
    if mind_in_data.exists():
        targets.append(mind_in_data)

    # Vestigios del transformer daemon (huérfanos de versiones anteriores)
    deepseek_dir = Path.home() / ".deepseek"
    for artifact in ("transformer.pid", "transformer.sock"):
        p = deepseek_dir / artifact
        if p.exists():
            targets.append(p)

    # Logs del transformer/orquestrador en /tmp
    for logfile in ("transformer.log", "orquestrator-trace.log"):
        p = Path("/tmp") / logfile
        if p.exists():
            targets.append(p)

    if not targets:
        print("Nada que limpiar. Las bases de datos ya estan vacias.")
        return

    # Matar proceso transformer zombie antes de borrar archivos
    _kill_transformer_zombie()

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
            if t.is_dir():
                shutil.rmtree(t)
            else:
                os.remove(t)
            print(f"Eliminado: {t}")
        except Exception as e:
            print(f"Error al eliminar {t}: {e}", file=sys.stderr)

    print("\nZora reseteada. La proxima sesion comenzara desde 0.")


if __name__ == "__main__":
    skip = "--yes" in sys.argv or "-y" in sys.argv
    nuke(skip_confirm=skip)
