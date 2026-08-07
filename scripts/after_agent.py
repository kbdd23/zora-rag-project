"""Entry point para el hook AfterAgent de DeepSeek CLI.

Uso: python3 scripts/after_agent.py
"""

import sys
import json
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from orquestrator import handle_after_agent


def main():
    try:
        input_data = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, IOError) as e:
        print(f"[zora] after_agent: error leyendo stdin: {e}", file=sys.stderr)
        print("{}")
        return

    session_id = input_data.get("session_id", "unknown")
    prompt = input_data.get("prompt", "")
    prompt_response = input_data.get("prompt_response", "")
    transcript_path = input_data.get("transcript_path", "")
    cwd = input_data.get("cwd", os.getcwd())

    try:
        result = handle_after_agent(
            session_id=session_id,
            prompt=prompt,
            prompt_response=prompt_response,
            cwd=cwd,
            transcript_path=transcript_path,
        )
    except Exception as e:
        print(f"[zora] after_agent: error: {e}", file=sys.stderr)
        print("{}")
        return

    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
