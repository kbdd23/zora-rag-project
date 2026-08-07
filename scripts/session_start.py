"""Entry point para el hook SessionStart de DeepSeek CLI.

Uso: python3 scripts/session_start.py

Lee el JSON del hook desde stdin, invoca al orquestrador,
e imprime el JSON de respuesta en stdout.
Todo log va a stderr.
"""

import sys
import json
import os

# Asegurar que lib/ está en el path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from orquestrator import handle_session_start


def main():
    try:
        input_data = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, IOError) as e:
        print(f"[zora] session_start: error leyendo stdin: {e}", file=sys.stderr)
        print("{}")
        return

    session_id = input_data.get("session_id", "unknown")
    cwd = input_data.get("cwd", os.getcwd())

    try:
        result = handle_session_start(session_id=session_id, cwd=cwd)
    except Exception as e:
        print(f"[zora] session_start: error: {e}", file=sys.stderr)
        print("{}")
        return

    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
