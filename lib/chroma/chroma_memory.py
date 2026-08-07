"""
Zora v3 — ChromaMemory: wrapper sobre ChromaDB.

Hipocampo (Sistema 1): guarda turnos completos como embeddings semanticos
y permite busqueda por similitud coseno.
"""

import chromadb
from chromadb.config import Settings


class ChromaMemory:
    """Persistencia vectorial de turnos conversacionales."""

    def __init__(self, persist_path: str):
        self.client = chromadb.PersistentClient(
            path=persist_path,
            settings=Settings(anonymized_telemetry=False),
        )
        self.collection = self.client.get_or_create_collection("zora_turns")

    # ---- Escritura ----

    def save(self, turno_id: str, text: str, role: str,
             session_id: str, mind_node_ids: list = None,
             timestamp: str = None, cwd: str = "") -> str:
        """Guarda un turno con embedding automatico (DefaultEmbeddingFunction, 384d)."""
        chroma_id = f"{session_id}_{turno_id}_{role}"
        metadata = {
            "turno_id": turno_id,
            "session_id": session_id,
            "role": role,
            "timestamp": timestamp or "",
            "mind_node_ids": ",".join(mind_node_ids) if mind_node_ids else "",
            "cwd": cwd or "",
        }
        self.collection.add(
            documents=[text],
            metadatas=[metadata],
            ids=[chroma_id],
        )
        return chroma_id

    # ---- Lectura ----

    def search(self, query: str, top_k: int = 5) -> list:
        """Busca turnos semanticamente similares a la query."""
        total = self.count()
        if total == 0:
            return []

        n = min(top_k, total)
        results = self.collection.query(
            query_texts=[query],
            n_results=n,
        )
        if not results or not results.get("ids") or not results["ids"][0]:
            return []

        parsed = []
        for i, chroma_id in enumerate(results["ids"][0]):
            metadata = results["metadatas"][0][i] if results.get("metadatas") else {}
            distance = results["distances"][0][i] if results.get("distances") else 1.0
            document = results["documents"][0][i] if results.get("documents") else ""

            mind_node_ids = []
            raw_ids = metadata.get("mind_node_ids", "")
            if raw_ids:
                mind_node_ids = [
                    nid.strip() for nid in raw_ids.split(",") if nid.strip()
                ]

            parsed.append({
                "chroma_id": chroma_id,
                "document": document,
                "metadata": metadata,
                "mind_node_ids": mind_node_ids,
                "distance": distance,
            })
        return parsed

    # ---- Recuperacion por turno ----

    def get_by_turno_id(self, session_id: str | None, turno_id: str) -> list:
        """Recupera todos los documentos (user + assistant) de un turno_id.

        Si session_id es None, no filtra por sesion (turno_id es UUID unico global).
        """
        try:
            results = self.collection.get(
                where={"turno_id": turno_id},
            )
            if not results or not results.get("ids"):
                return []

            parsed = []
            for i, chroma_id in enumerate(results["ids"]):
                metadata = results["metadatas"][i] if results.get("metadatas") else {}
                # Confirmar que pertenece a la sesion esperada (si se especifico)
                if session_id is not None and metadata.get("session_id") != session_id:
                    continue
                document = results["documents"][i] if results.get("documents") else ""
                parsed.append({
                    "chroma_id": chroma_id,
                    "document": document,
                    "metadata": metadata,
                })
            return parsed
        except Exception:
            return []

    # ---- Vinculacion ----

    def link_mind_node(self, chroma_id: str, mind_node_id: str):
        """Asocia un turno de ChromaDB con un nodo de mind."""
        existing = self.collection.get(ids=[chroma_id])
        if not existing or not existing.get("ids"):
            return

        metadata = existing["metadatas"][0].copy() if existing.get("metadatas") else {}
        raw_ids = metadata.get("mind_node_ids", "")
        current_ids = (
            [nid.strip() for nid in raw_ids.split(",") if nid.strip()]
            if raw_ids else []
        )
        if mind_node_id not in current_ids:
            current_ids.append(mind_node_id)
        metadata["mind_node_ids"] = ",".join(current_ids)

        self.collection.update(
            ids=[chroma_id],
            metadatas=[metadata],
        )

    # ---- Rewind: conteo y poda por sesion ----

    def count_by_session(self, session_id: str) -> int:
        """Cuantos turnos hay guardados para una sesion especifica."""
        try:
            results = self.collection.get(
                where={"session_id": session_id},
            )
            if results and results.get("ids"):
                return len(results["ids"])
        except Exception:
            pass
        return 0

    def prune_last_by_session(self, session_id: str, count: int):
        """Elimina los ultimos `count` turnos de una sesion.

        Ordena por timestamp (ISO 8601) para garantizar orden cronologico.
        Usado durante rewind: si el usuario volvio a un punto anterior
        de la sesion, los turnos posteriores sobran.

        sorted() de Python es estable: docs con mismo timestamp (mismo
        turno, user+assistant) mantienen orden relativo. Como count
        siempre es par, los pares se preservan integros.
        """
        if count <= 0:
            return
        try:
            results = self.collection.get(
                where={"session_id": session_id},
            )
            if not results or not results.get("ids"):
                return

            # Ordenar por timestamp ascendente (NO por chroma_id — UUID4 es aleatorio).
            # Empaquetar (id, ts) para ordenar sin perder la referencia al id.
            paired = []
            for i, cid in enumerate(results["ids"]):
                ts = (results["metadatas"][i] or {}).get("timestamp", "")
                paired.append((cid, ts))
            paired.sort(key=lambda x: x[1] or "")
            to_delete = [p[0] for p in paired[-count:]] if count < len(paired) else [p[0] for p in paired]
            if to_delete:
                self.collection.delete(ids=to_delete)
        except Exception:
            pass

    # ---- Turnos recientes ----

    def get_recent_turns(self, session_id: str | None = None, limit: int = 5) -> list:
        """Devuelve los ultimos N turnos (user + assistant).

        Si session_id es None, busca en TODAS las sesiones.
        Cada entrada es un dict con 'turno_id', 'user', 'assistant', 'timestamp'.
        Ordenados por timestamp ascendente (mas antiguo primero) —
        optimizado para prompts de LLM: el agente procesa la historia
        en orden cronologico natural.
        """
        try:
            if session_id is not None:
                results = self.collection.get(
                    where={"session_id": session_id},
                )
            else:
                results = self.collection.get()
            if not results or not results.get("ids"):
                return []

            # Agrupar por turno_id
            turns = {}
            for i, chroma_id in enumerate(results["ids"]):
                metadata = results["metadatas"][i] if results.get("metadatas") else {}
                tid = metadata.get("turno_id", "")
                if not tid:
                    continue
                document = results["documents"][i] if results.get("documents") else ""
                role = metadata.get("role", "")
                ts = metadata.get("timestamp", "")

                if tid not in turns:
                    turns[tid] = {"turno_id": tid, "user": "", "assistant": "", "timestamp": ts,
                                  "cwd": ""}
                if role == "user":
                    turns[tid]["user"] = document
                    cwd_val = metadata.get("cwd", "")
                    if cwd_val:
                        turns[tid]["cwd"] = cwd_val
                elif role == "assistant":
                    turns[tid]["assistant"] = document
                if role == "user" and ts:
                    turns[tid]["timestamp"] = ts

            # Ordenar por timestamp ascendente (ISO 8601, mas antiguo primero).
            # NOTA: turno_id es UUID4 (aleatorio) — NO tiene orden cronologico.
            # El orden ascendente es optimo para LLMs: procesan la narrativa
            # en secuencia natural, acumulando contexto hacia el presente.
            sorted_turns = sorted(turns.values(), key=lambda t: t["timestamp"] or "", reverse=False)
            return sorted_turns[-limit:]  # ultimos N = mas recientes
        except Exception:
            return []

    def get_by_mind_node_id(self, mind_node_id: str) -> list:
        """Busca documentos en ChromaDB asociados a un nodo de mind.

        Filtra por substring en el campo mind_node_ids (string con IDs
        separados por coma). Retorna lista de dicts con chroma_id,
        document y metadata.
        """
        try:
            results = self.collection.get()
            if not results or not results.get("ids"):
                return []
            parsed = []
            for i, chroma_id in enumerate(results["ids"]):
                metadata = results["metadatas"][i] if results.get("metadatas") else {}
                raw_ids = metadata.get("mind_node_ids", "")
                if mind_node_id not in raw_ids:
                    continue
                document = results["documents"][i] if results.get("documents") else ""
                parsed.append({
                    "chroma_id": chroma_id,
                    "document": document,
                    "metadata": metadata,
                })
            return parsed
        except Exception:
            return []

    # ---- Utilidades ----

    def count(self) -> int:
        """Total de turnos guardados."""
        return self.collection.count()

    def delete_session(self, session_id: str):
        """Elimina todos los turnos de una sesion (para nuke)."""
        try:
            results = self.collection.get(
                where={"session_id": session_id},
            )
            if results and results.get("ids"):
                self.collection.delete(ids=results["ids"])
        except Exception:
            pass
