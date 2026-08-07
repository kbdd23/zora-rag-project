"""Entry point para el hook BeforeAgent de DeepSeek CLI.

Uso: python3 scripts/before_agent.py

v3.2.0: solo ChromaDB (intuicion). transcript_path eliminado.
"""

import sys
import json
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from orquestrator import handle_before_agent


def main():
    try:
        input_data = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, IOError) as e:
        print(f"[zora] before_agent: error leyendo stdin: {e}", file=sys.stderr)
        print("{}")
        return

    prompt = input_data.get("prompt", "")
    session_id = input_data.get("session_id", "unknown")
    cwd = input_data.get("cwd", os.getcwd())

    if not prompt or not prompt.strip():
        print("{}")
        return

    try:
        result = handle_before_agent(
            prompt=prompt,
            session_id=session_id,
            cwd=cwd,
        )
    except Exception as e:
        print(f"[zora] before_agent: error: {e}", file=sys.stderr)
        print("{}")
        return

    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
