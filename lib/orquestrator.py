"""Zora v3.4.2 - Orquestrador.

Documentacion: ../docs/, CHANGELOG.txt
"""

import os
import sys
import json
import uuid
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import redirect_stdout

from config import (
    SIMILARITY_THRESHOLD,
    SEARCH_TOP_K,
    MIND_PY,
    ZORA_DB_PATH,
    VERSION,
)
from sqlite_memory import SQLiteMemory

import re

CHILE_TZ = ZoneInfo("America/Santiago")

# Caracteres de control y artefactos visuales del CLI que ensucian los prompts
_UNICODE_CRUFT = re.compile(
    r"[\u2500-\u257f\u2580-\u259f\u25a0-\u25ff\u2600-\u26ff"
    r"\u2700-\u27bf\u2800-\u28ff\u2b00-\u2bff]"
)


def _clean_prompt(text: str) -> str:
    """Limpia artefactos visuales del CLI y normaliza el texto."""
    text = _UNICODE_CRUFT.sub("", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# Patrones para resumir respuestas del agente
_RE_FENCE = re.compile(r"```[^\n]*\n.*?```", re.DOTALL)
_RE_INLINE_CODE = re.compile(r"`[^`]+`")
_RE_TOOL_CALLS = re.compile(
    r"<invoke name=\"[^\"]+\">.*?</invoke>", re.DOTALL
)
_RE_XML_TAGS = re.compile(
    r"</?(?:function_calls|invoke|parameter|xml_tag|thinking)[^>]*>", re.DOTALL
)
_RESPONSE_MAX_CHARS = 1500


def _summarize_response(text: str) -> str:
    """Resume la respuesta del agente: elimina codigo, tool calls y ruido.

    - Bloques de codigo (``` ```) -> [codigo]
    - Tool calls (<invoke>...</invoke>) -> [herramienta]
    - Inline code (`...`) -> [codigo]
    - Trunca a {_RESPONSE_MAX_CHARS} chars
    - Si queda vacio -> [acciones del agente]
    """
    if not text or not text.strip():
        return "[acciones del agente]"

    text = _RE_FENCE.sub(" [codigo] ", text)
    text = _RE_TOOL_CALLS.sub(" [herramienta] ", text)
    text = _RE_INLINE_CODE.sub(" [codigo] ", text)
    text = _RE_XML_TAGS.sub("", text)
    text = _UNICODE_CRUFT.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()

    if not text:
        return "[acciones del agente]"

    if len(text) > _RESPONSE_MAX_CHARS:
        text = text[:_RESPONSE_MAX_CHARS - 3] + "..."

    return text


# ---- Inferencia de tipo para mind ---- 

# Palabras clave para inferir el tipo de memoria (mind: semantic|episodic|procedural|decision)
_EPISODIC_WORDS = (
    "ayer", "hoy pasó", "ocurrió", "hubo un", "se rompió", "crasheó",
    "deployé", "lancé", "se cayó", "falló", "acaba de", "me pasó",
    "me encontré con", "me topé con",
)
_DECISION_WORDS = (
    "decidí", "decidimos", "voy a usar", "elegí", "opto por",
    "queda así", "se queda con", "definitivo", "decision",
    "definimos", "cerramos con", "vamos con", "nos quedamos con",
)
_PROCEDURAL_WORDS = (
    "prefiero", "siempre usa", "nunca uses", "hay que", "conviene",
    "acordate", "no te olvides", "cada vez que", "recuerda",
    "cuando quieras", "la forma correcta", "el procedimiento",
    "la convención", "usa siempre", "no uses",
)


def _infer_type(prompt: str) -> str:
    """Infiera el tipo mind (semantic|episodic|procedural|decision) del turno.
    Solo analiza el prompt del usuario.
    Precedencia: decision > procedural > episodic  --  una decision
    sigue siendo decision aunque haya ocurrido ayer. """
    text = prompt.lower()
    for w in _DECISION_WORDS:
        if w in text:
            return "decision"
    for w in _PROCEDURAL_WORDS:
        if w in text:
            return "procedural"
    for w in _EPISODIC_WORDS:
        if w in text:
            return "episodic"
    return "semantic"


_LIB_DIR = Path(__file__).resolve().parent
NL = chr(10)
DEVNULL = open(os.devnull, "w")


def _count_real_turns(transcript_path: str) -> int:
    """Cuenta turnos reales del usuario desde el transcript JSONL."""
    if not transcript_path:
        return 0
    try:
        path = Path(transcript_path)
        if not path.exists() or not path.is_file():
            return 0
        count = 0
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                if '"type":"user"' in line or '"type": "user"' in line:
                    count += 1
        return count
    except (OSError, UnicodeDecodeError):
        return 0


def _sync_rewind(storage, session_id: str, transcript_path: str):
    """Sincroniza SQLite con el transcript tras un rewind."""
    real_turns = _count_real_turns(transcript_path)
    if real_turns == 0:
        return 0
    stored_docs = storage.count_docs_by_session(session_id)
    expected_docs = real_turns * 2
    if stored_docs > expected_docs:
        excess = stored_docs - expected_docs
        storage.prune_last_by_session(session_id, excess)
        print(
            f"[zora] rewind: podados {excess} docs (N={real_turns}, "
            f"esperado={expected_docs}, M={stored_docs})",
            file=sys.stderr,
        )
        return excess
    return 0


def _init_mind(cwd: str):
    """Importa mind.py y ejecuta init/_ensure con stdout suprimido."""
    mind_path = _LIB_DIR / MIND_PY
    if not mind_path.exists():
        raise FileNotFoundError(
            f"mind.py no encontrado en {mind_path}. Ejecuta setup.sh primero."
        )
    mind_dir = str(mind_path.parent)
    if mind_dir not in sys.path:
        sys.path.insert(0, mind_dir)
    import mind as mind_module
    # Memoria global unificada (~/.mind)  --  continuidad narrativa entre workspaces
    project_root = Path.home()
    mind_instance = mind_module.Mind(project_root=str(project_root))
    with redirect_stdout(DEVNULL):
        if not (project_root / ".mind").exists():
            mind_instance.init()
        else:
            mind_instance._ensure()
    return mind_instance


def _init_storage(cwd: str):
    """Inicializa SQLiteMemory en Zora/data/zora.db."""
    db_path = (_LIB_DIR / ZORA_DB_PATH).resolve()
    return SQLiteMemory(db_path=str(db_path))


def _format_intuition(search_hits, threshold):
    """Filtra SOLO hits de alta similitud. Retorna (lines, found).

    Cada hit puede tener 'pair_document' (respuesta del assistant),
    'cwd' en metadata, y metadatos de mind (mind_type, mind_confidence,
    mind_weight) inyectados por _enrich_hits_with_mind().
    """
    high_similarity = [
        h for h in search_hits
        if h["distance"] < (1.0 - threshold)
    ]
    if not high_similarity:
        return [], False

    lines = ["", "## Intuicion: Esto se parece a...", ""]
    for hit in high_similarity:
        role = hit["metadata"].get("role", "?")
        ts = hit["metadata"].get("timestamp", "")[:16]
        cwd = hit["metadata"].get("cwd", "")
        doc = hit["document"]
        if len(doc) > 300:
            doc = doc[:297] + "..."
        location = f" @ {'/'.join(Path(cwd).parts[-2:])}" if cwd else ""

        tag_str = _format_mind_tags(
            hit.get("mind_type"), hit.get("mind_weight")
        )

        lines.append(f"- [{role}]{tag_str}{location} ({ts}) {doc}")

        # Mostrar la respuesta del assistant si existe
        pair_doc = hit.get("pair_document", "")
        if pair_doc:
            if len(pair_doc) > 300:
                pair_doc = pair_doc[:297] + "..."
            lines.append(f"  ↳ [assistant] {pair_doc}")

        if hit.get("mind_node_ids"):
            ids_str = ", ".join(hit["mind_node_ids"])
            lines.append(f"  Hechos asociados: {ids_str}")
    return lines, True


# ---- Enriquecimiento SQLite -> mind (join) ----

def _format_mind_tags(mind_type: str | None, mind_weight: float | None) -> str:
    """Formatea etiquetas de mind para mostrar en el contexto inyectado.

    - Tipo no semantico: muestra el tipo (decision, procedural, episodic)
    - Peso decaido (<0.5): muestra alerta con el valor numerico
    - Retorna string vacio si no hay nada destacable.
    """
    tags = []
    if mind_type and mind_type != "semantic":
        tags.append(mind_type)
    if mind_weight is not None and mind_weight < 0.5:
        tags.append(f"decaido:{mind_weight:.2f}")
    return f" [{' | '.join(tags)}]" if tags else ""


def _enrich_hits_with_mind(search_hits, mind):
    """Para cada hit de SQLite, busca sus nodos en mind y agrega
    mind_type, mind_confidence, mind_weight al dict del hit.

    Usa mind_node_ids del metadata como puente. Si un hit
    no tiene nodos asociados, los campos quedan en None.
    """
    for hit in search_hits:
        node_ids = hit.get("mind_node_ids", [])
        if not node_ids:
            hit["mind_type"] = None
            hit["mind_confidence"] = None
            hit["mind_weight"] = None
            continue
        nid = node_ids[0]
        node = mind.hippo.nodes.get(nid)
        if node:
            hit["mind_type"] = node.get("type", "semantic")
            hit["mind_confidence"] = node.get("confidence", 1.0)
            hit["mind_weight"] = node.get("weight", 1.0)
        else:
            hit["mind_type"] = None
            hit["mind_confidence"] = None
            hit["mind_weight"] = None


# ---- Handlers ----

def handle_session_start(session_id: str, cwd: str) -> dict:
    """SessionStart: inyecta los 8 hechos mas calientes de mind."""
    os.environ["MIND_SESSION"] = session_id
    mind = _init_mind(cwd)
    storage = _init_storage(cwd)

    total_hechos = len(mind.hippo.nodes)
    total_turnos = storage.count()

    try:
        with redirect_stdout(DEVNULL):
            context = mind.context(as_json=True)
    except Exception as e:
        print(f"[zora] mind.context() fallo: {e}", file=sys.stderr)
        return {
            "systemMessage": f"Zora v{VERSION} | {total_hechos} hechos · {total_turnos} turnos"
        }

    if not context or not context.get("memories"):
        return {
            "systemMessage": f"Zora v{VERSION} | {total_hechos} hechos · {total_turnos} turnos"
        }

    lines = ["## Zora  --  Memoria activa", ""]
    lines.append("Estos son los hechos mas relevantes para esta sesion:")
    lines.append("")
    # Invertimos el orden: del mas antiguo al mas reciente (anti-antropocentrico).
    # Los LLM atienden mejor una narrativa cronologica ascendente que una
    # donde el final aparece primero (recency bias).
    for mem in reversed(context["memories"]):
        mem_id = mem.get("id", "?")
        short_id = mem_id[:12] if len(mem_id) > 12 else mem_id

        # ---- Join mind: tipo, peso y timestamp del nodo ----
        node = mind.hippo.nodes.get(mem_id)
        mind_type = node.get("type") if node else None
        mind_weight = node.get("weight") if node else None
        tag_str = _format_mind_tags(mind_type, mind_weight)
        ts_str = ""
        if node:
            created = node.get("created", "")
            if created:
                ts_str = f" ({created[:16]})"

        # ---- Join SQLite: cwd del proyecto donde se genero ----
        cwd_str = ""
        try:
            storage_docs = storage.get_by_mind_node_id(mem_id)
            if storage_docs:
                doc_cwd = storage_docs[0].get("metadata", {}).get("cwd", "")
                if doc_cwd:
                    cwd_short = "/".join(Path(doc_cwd).parts[-2:]) or doc_cwd
                    cwd_str = f" @ {cwd_short}"
        except Exception:
            pass

        text = mem.get("text", "")
        if " | assistant: " in text:
            parts = text.split(" | assistant: ", 1)
            user_part = parts[0]
            assistant_part = parts[1]
            lines.append(
                f"- [{short_id}]{tag_str}{cwd_str}{ts_str} {user_part} "
                f"(peso: {mem.get('weight', 0):.2f})"
            )
            if assistant_part:
                lines.append(f"  ↳ assistant: {assistant_part}")
        else:
            lines.append(
                f"- [{short_id}]{tag_str}{cwd_str}{ts_str} {text} "
                f"(peso: {mem.get('weight', 0):.2f})"
            )

    # ---- Turnos recientes (ultimos 5 turnos de SQLite, user + assistant) ----
    # Cross-session: recupera los 5 turnos mas recientes de CUALQUIER sesion.
    # Asi Zora mantiene memoria a corto plazo aunque cambies de workspace o sesion.
    recent_turn_count = 0
    try:
        recent_turns = storage.get_recent_turns(limit=5)
    except Exception as e:
        print(f"[zora] SQLite recent fallo: {e}", file=sys.stderr)
        recent_turns = []
    if recent_turns:
        lines.extend(["", "## Turnos recientes", ""])
        for turn in recent_turns:
            tid = turn["turno_id"][:12]
            ts = turn["timestamp"][:16] if turn["timestamp"] else "?"
            user_text = _clean_prompt(turn["user"]) if turn["user"] else "(sin prompt)"
            assistant_text = _clean_prompt(turn["assistant"]) if turn["assistant"] else ""

            # ---- Join mind: buscar tipo y peso del nodo asociado ----
            mind_type = None
            mind_weight = None
            try:
                storage_docs = storage.get_by_turno_id(None, turn["turno_id"])
                for doc in storage_docs:
                    node_ids = doc.get("metadata", {}).get("mind_node_ids", "")
                    if node_ids:
                        nid = node_ids.split(",")[0].strip()
                        node = mind.hippo.nodes.get(nid)
                        if node:
                            mind_type = node.get("type")
                            mind_weight = node.get("weight")
                        break
            except Exception:
                pass
            tag_str = _format_mind_tags(mind_type, mind_weight)

            turn_cwd = turn.get("cwd", "")
            cwd_short = "/".join(Path(turn_cwd).parts[-2:]) or turn_cwd
            cwd_info = f" @ {cwd_short}" if turn_cwd else ""
            lines.append(f"- [{tid}]{tag_str}{cwd_info} ({ts}) user: {user_text}")
            if assistant_text:
                lines.append(f"  ↳ assistant: {assistant_text}")
        recent_turn_count = len(recent_turns)

    if context.get("cortex"):
        cortex_files = context["cortex"]
        if cortex_files:
            lines.extend(["", "### Temas consolidados", ""])
            for cf in cortex_files:
                lines.append(f"- {cf}")
    pending = context.get("pending", 0)
    if pending:
        lines.append("")
        lines.append(f"({pending} hechos pendientes de revision con `mind pending`)")

    additional_context = NL.join(lines)
    print(
        f"[zora] SessionStart: {len(context['memories'])} hechos + "
        f"{recent_turn_count} turnos recientes (SQLite) inyectados, {pending} pendientes",
        file=sys.stderr,
    )
    return {
        "systemMessage": f"Zora v{VERSION} | {total_hechos} hechos · {total_turnos} turnos",
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": additional_context,
        },
    }


def handle_before_agent(prompt: str, session_id: str, cwd: str) -> dict:
    """BeforeAgent: inyeccion de intuicion semantica (Sistema 1) en cada turno.

    Busca en SQLite turnos similares, enriquece los hits con metadatos
    de mind (type, confidence, weight) via join por mind_node_ids, y
    formatea el contexto inyectado.
    """
    os.environ["MIND_SESSION"] = session_id
    storage = _init_storage(cwd)
    try:
        mind = _init_mind(cwd)
    except Exception as e:
        print(f"[zora] _init_mind() fallo en BeforeAgent: {e}", file=sys.stderr)
        mind = None

    # ---- Sistema 1: SQLite ----
    try:
        search_hits = storage.search(prompt, top_k=SEARCH_TOP_K)
    except Exception as e:
        print(f"[zora] SQLite.search() fallo: {e}", file=sys.stderr)
        return {}

    # ---- Enriquecer hits user con su par assistant ----
    seen_turnos = set()
    for hit in search_hits:
        hit["pair_document"] = ""
        tid = hit["metadata"].get("turno_id", "")
        sid = hit["metadata"].get("session_id", "")
        role = hit["metadata"].get("role", "")
        if tid and tid not in seen_turnos:
            seen_turnos.add(tid)
            pairs = storage.get_by_turno_id(sid, tid)
            for pair in pairs:
                if pair["metadata"].get("role") != role:
                    hit["pair_document"] = pair["document"]
                    break

    # ---- Join SQLite -> mind: enriquecer con type/confidence/weight ----
    if mind is not None:
        _enrich_hits_with_mind(search_hits, mind)

    intuition_lines, has_intuition = _format_intuition(
        search_hits, SIMILARITY_THRESHOLD
    )
    intuition_count = len([h for h in search_hits
                           if h["distance"] < (1.0 - SIMILARITY_THRESHOLD)])

    intuition_label = " [INTUITION]" if has_intuition else ""
    print(
        f"[zora] BeforeAgent{intuition_label}: "
        f"storage_intuition={intuition_count}",
        file=sys.stderr,
    )

    if not has_intuition:
        return {}

    additional_context = NL.join(intuition_lines)
    result = {
        "hookSpecificOutput": {
            "hookEventName": "BeforeAgent",
            "additionalContext": additional_context,
        }
    }
    result["systemMessage"] = f"Intuicion: {intuition_count} recuerdos"
    return result


def _extract_last_response(transcript_path: str) -> str | None:
    """Extrae la ultima respuesta del agente desde el transcript JSONL.

    Retorna el texto limpio o None si no se pudo leer.
    El transcript es JSONL con lineas type=gemini (asistente) y type=user.
    """
    if not transcript_path:
        return None
    try:
        path = Path(transcript_path)
        if not path.exists() or not path.is_file():
            return None
        last_response = None
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("type") == "gemini":
                    content = obj.get("content", "")
                    if content and content.strip():
                        last_response = content
        return last_response
    except (OSError, UnicodeDecodeError):
        return None


def handle_after_agent(session_id: str, prompt: str,
                        prompt_response: str, cwd: str,
                        transcript_path: str = "") -> dict:
    """AfterAgent: guarda turnos en SQLite y recuerda en mind.

    Usa el transcript como fuente primaria para la respuesta del agente
    (evita corrupcion de word-wrap del CLI). Fallback a prompt_response.
    """
    os.environ["MIND_SESSION"] = session_id
    mind = _init_mind(cwd)
    storage = _init_storage(cwd)

    # ---- Rewind sync: podar turnos huerfanos si el transcript se trunco ----
    if transcript_path:
        _sync_rewind(storage, session_id, transcript_path)

    turno_id = str(uuid.uuid4())
    timestamp = datetime.now(CHILE_TZ).isoformat()

    # Fuente primaria: transcript (limpio, sin word-wrap del CLI)
    response_text = prompt_response
    if transcript_path:
        extracted = _extract_last_response(transcript_path)
        if extracted:
            response_text = extracted
            print("[zora] AfterAgent: usando respuesta del transcript", file=sys.stderr)
        else:
            print("[zora] AfterAgent: transcript vacio/inaccesible, usando prompt_response", file=sys.stderr)

    saved = 0
    remembered = False
    node_id = None
    prompt_clean = _clean_prompt(prompt) if prompt else ""
    response_summary = _summarize_response(response_text) if response_text else ""

    # ---- mind: crear nodo PRIMERO para obtener el node_id ----
    if prompt_clean and len(prompt_clean) > 20:
        combined_parts = [f"user: {prompt_clean[:_RESPONSE_MAX_CHARS]}"]
        if response_summary and response_summary != "[acciones del agente]" and len(response_summary) > 20:
            combined_parts.append(f"assistant: {response_summary[:_RESPONSE_MAX_CHARS]}")
        combined = " | ".join(combined_parts)
        mind_type = _infer_type(prompt_clean)
        try:
            with redirect_stdout(DEVNULL):
                node_id = mind.hippo.remember(
                    combined,
                    confidence=0.6,
                    metadata={
                        "type": mind_type,
                        "source_trust": "user",
                        "scope": "project",
                    },
                )
            remembered = True
        except Exception as e:
            print(f"[zora] mind.remember() fallo (intento 1): {e}", file=sys.stderr)
            # Reintento: unica segunda oportunidad antes de rendirse
            try:
                with redirect_stdout(DEVNULL):
                    node_id = mind.hippo.remember(
                        combined,
                        confidence=0.6,
                        metadata={
                            "type": mind_type,
                            "source_trust": "user",
                            "scope": "project",
                        },
                    )
                remembered = True
                print(f"[zora] mind.remember() recuperado en reintento: {node_id[:12]}", file=sys.stderr)
            except Exception as e2:
                print(f"[zora] mind.remember() reintento fallo: {e2}", file=sys.stderr)

    # ---- SQLite: guardar con referencia al nodo de mind ----
    mind_node_ids = [node_id] if node_id else None
    if prompt and prompt.strip():
        try:
            storage.save(
                turno_id=turno_id, text=_clean_prompt(prompt.strip()), role="user",
                session_id=session_id, timestamp=timestamp, cwd=cwd,
                mind_node_ids=mind_node_ids,
            )
            saved += 1
        except Exception as e:
            print(f"[zora] SQLite.save(user) fallo: {e}", file=sys.stderr)
    if response_text and response_text.strip():
        try:
            summarized = _summarize_response(response_text)
            storage.save(
                turno_id=turno_id, text=summarized,
                role="assistant", session_id=session_id, timestamp=timestamp,
                cwd=cwd, mind_node_ids=mind_node_ids,
            )
            saved += 1
        except Exception as e:
            print(f"[zora] SQLite.save(assistant) fallo: {e}", file=sys.stderr)

    # ---- Recuperacion inversa: tercer y ultimo intento con link_mind_node ----
    if node_id is None and saved > 0 and prompt_clean and len(prompt_clean) > 20:
        try:
            with redirect_stdout(DEVNULL):
                node_id = mind.hippo.remember(
                    combined,
                    confidence=0.6,
                    metadata={
                        "type": mind_type,
                        "source_trust": "user",
                        "scope": "project",
                    },
                )
            remembered = True
            # Coser SQLite → mind: los docs ya existen, solo vincular
            for role in ("user", "assistant"):
                doc_id = f"{session_id}_{turno_id}_{role}"
                storage.link_mind_node(doc_id, node_id)
            print(
                f"[zora] mind.remember() + link_mind_node recuperado: {node_id[:12]}",
                file=sys.stderr,
            )
        except Exception as e3:
            print(f"[zora] mind.remember() irrecuperable: {e3}", file=sys.stderr)

    print(
        f"[zora] AfterAgent: {saved} turnos en SQLite, "
        f"recordado mind: {remembered}, total SQLite: {storage.count()}",
        file=sys.stderr,
    )
    return {"systemMessage": f"{saved} turnos guardados"}


def handle_session_end(session_id: str, cwd: str) -> dict:
    """SessionEnd: ejecuta consolidacion de mind (dream cycle)."""
    os.environ["MIND_SESSION"] = session_id
    mind = _init_mind(cwd)
    try:
        with redirect_stdout(DEVNULL):
            mind.dream()
        print("[zora] SessionEnd: dream ejecutado", file=sys.stderr)
    except Exception as e:
        print(f"[zora] mind.dream() fallo: {e}", file=sys.stderr)
    return {"systemMessage": "Sesion consolidada"}
