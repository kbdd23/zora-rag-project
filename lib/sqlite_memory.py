"""
Zora v3 — SQLiteMemory: almacenamiento vectorial sobre SQLite + sqlite-vec.

Hipocampo (Sistema 1): guarda turnos completos como embeddings semanticos
y permite busqueda por similitud coseno. Reemplaza a ChromaMemory.

Schema:
  documents (rowid INTEGER PK, doc_id TEXT UNIQUE, turno_id, session_id,
             role, text, timestamp, cwd, mind_node_ids)
  vec_documents USING vec0(embedding float[384])  -- mismo rowid que documents
"""

import sqlite3
import sqlite_vec
import numpy as np
from pathlib import Path
from fastembed import TextEmbedding

EMBEDDING_DIM = 384
_DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


class SQLiteMemory:
    """Persistencia vectorial de turnos conversacionales sobre SQLite + sqlite-vec.

    Usa fastembed (ONNX) para embeddings locales. Sin dependencia de chromadb.
    """

    def __init__(self, db_path: str, model_name: str = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")

        # Cargar extension sqlite-vec
        self._vec_available = False
        try:
            self.conn.enable_load_extension(True)
            sqlite_vec.load(self.conn)
            self._vec_available = True
        except Exception as e:
            print(f"[zora] sqlite-vec no disponible: {e}. "
                  "Busqueda vectorial deshabilitada.", flush=True)

        self._init_schema()
        self._ef = TextEmbedding(model_name=model_name or _DEFAULT_MODEL)

    def _init_schema(self):
        """Crea las tablas si no existen."""
        cur = self.conn.cursor()

        cur.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                rowid       INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id      TEXT UNIQUE NOT NULL,
                turno_id    TEXT NOT NULL,
                session_id  TEXT NOT NULL,
                role        TEXT NOT NULL,
                text        TEXT NOT NULL,
                timestamp   TEXT DEFAULT '',
                cwd         TEXT DEFAULT '',
                mind_node_ids TEXT DEFAULT ''
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_docs_session "
                     "ON documents(session_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_docs_turno "
                     "ON documents(turno_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_docs_mind "
                     "ON documents(mind_node_ids)")

        if self._vec_available:
            try:
                cur.execute(f"""
                    CREATE VIRTUAL TABLE IF NOT EXISTS vec_documents
                    USING vec0(embedding float[{EMBEDDING_DIM}])
                """)
            except Exception as e:
                print(f"[zora] vec0 creation fallo: {e}", flush=True)
                self._vec_available = False

        self.conn.commit()

    # ---- Embeddings ----

    def _embed(self, texts: list) -> list:
        """Genera embeddings locales via fastembed (ONNX, sin PyTorch)."""
        if not texts:
            return []
        return list(self._ef.embed(texts))

    # ---- Escritura ----

    def save(self, turno_id: str, text: str, role: str,
             session_id: str, mind_node_ids: list = None,
             timestamp: str = None, cwd: str = "") -> str:
        """Guarda un turno con embedding. Retorna el doc_id (mismo formato que antes)."""
        doc_id = f"{session_id}_{turno_id}_{role}"
        mind_str = ",".join(mind_node_ids) if mind_node_ids else ""

        cur = self.conn.cursor()
        cur.execute("""
            INSERT INTO documents (doc_id, turno_id, session_id, role, text,
                                   timestamp, cwd, mind_node_ids)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (doc_id, turno_id, session_id, role, text,
              timestamp or "", cwd or "", mind_str))

        rowid = cur.lastrowid

        # Generar embedding e insertar en la tabla virtual
        if self._vec_available and rowid:
            try:
                emb = self._embed([text])[0]
                emb_bytes = np.array(emb, dtype=np.float32).tobytes()
                cur.execute("""
                    INSERT INTO vec_documents (rowid, embedding)
                    VALUES (?, ?)
                """, (rowid, emb_bytes))
            except Exception as e:
                print(f"[zora] vec insert fallo: {e}", flush=True)

        self.conn.commit()
        return doc_id

    # ---- Lectura: busqueda semantica ----

    def search(self, query: str, top_k: int = 5) -> list:
        """Busca turnos semanticamente similares a la query."""
        total = self.count()
        if total == 0:
            return []

        n = min(top_k, total)

        if not self._vec_available:
            return []

        try:
            emb = self._embed([query])[0]
            emb_bytes = np.array(emb, dtype=np.float32).tobytes()

            results = self.conn.execute("""
                SELECT d.doc_id, d.text, d.turno_id, d.session_id, d.role,
                       d.timestamp, d.cwd, d.mind_node_ids,
                       vec_distance_cosine(v.embedding, ?) as distance
                FROM vec_documents v
                JOIN documents d ON v.rowid = d.rowid
                ORDER BY distance
                LIMIT ?
            """, (emb_bytes, n)).fetchall()
        except Exception as e:
            print(f"[zora] vec search fallo: {e}", flush=True)
            return []

        parsed = []
        for row in results:
            distance = row["distance"]
            if distance is None:
                distance = 1.0

            mind_node_ids = []
            raw_ids = row["mind_node_ids"] or ""
            if raw_ids:
                mind_node_ids = [nid.strip() for nid in raw_ids.split(",") if nid.strip()]

            parsed.append({
                "doc_id": row["doc_id"],       # nombre heredado — el orquestrador espera 'doc_id'
                "document": row["text"],
                "metadata": {
                    "turno_id": row["turno_id"],
                    "session_id": row["session_id"],
                    "role": row["role"],
                    "timestamp": row["timestamp"],
                    "cwd": row["cwd"],
                    "mind_node_ids": raw_ids,
                },
                "mind_node_ids": mind_node_ids,
                "distance": distance,
            })
        return parsed

    # ---- Recuperacion por turno ----

    def get_by_turno_id(self, session_id: str | None, turno_id: str) -> list:
        """Recupera todos los documentos (user + assistant) de un turno_id."""
        try:
            if session_id is not None:
                rows = self.conn.execute(
                    "SELECT doc_id, text, turno_id, session_id, role, "
                    "timestamp, cwd, mind_node_ids "
                    "FROM documents WHERE turno_id = ? AND session_id = ?",
                    (turno_id, session_id)
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT doc_id, text, turno_id, session_id, role, "
                    "timestamp, cwd, mind_node_ids "
                    "FROM documents WHERE turno_id = ?",
                    (turno_id,)
                ).fetchall()

            parsed = []
            for row in rows:
                parsed.append({
                    "doc_id": row["doc_id"],
                    "document": row["text"],
                    "metadata": {
                        "turno_id": row["turno_id"],
                        "session_id": row["session_id"],
                        "role": row["role"],
                        "timestamp": row["timestamp"],
                        "cwd": row["cwd"],
                        "mind_node_ids": row["mind_node_ids"] or "",
                    },
                })
            return parsed
        except Exception:
            return []

    # ---- Vinculacion ----

    def link_mind_node(self, doc_id: str, mind_node_id: str):
        """Asocia un documento con un nodo de mind."""
        try:
            row = self.conn.execute(
                "SELECT mind_node_ids FROM documents WHERE doc_id = ?",
                (doc_id,)
            ).fetchone()
            if not row:
                return

            current = row["mind_node_ids"] or ""
            current_ids = [nid.strip() for nid in current.split(",") if nid.strip()] if current else []
            if mind_node_id not in current_ids:
                current_ids.append(mind_node_id)
            new_ids = ",".join(current_ids)

            self.conn.execute(
                "UPDATE documents SET mind_node_ids = ? WHERE doc_id = ?",
                (new_ids, doc_id)
            )
            self.conn.commit()
        except Exception:
            pass

    # ---- Rewind: conteo y poda por sesion ----

    def count_docs_by_session(self, session_id: str) -> int:
        """Cuantos documentos hay guardados para una sesion especifica.

        Cada turno produce 2 documentos (user + assistant), por lo que
        la cuenta real de turnos es docs / 2.
        """
        try:
            row = self.conn.execute(
                "SELECT COUNT(*) as cnt FROM documents WHERE session_id = ?",
                (session_id,)
            ).fetchone()
            return row["cnt"] if row else 0
        except Exception:
            return 0

    def prune_last_by_session(self, session_id: str, count: int):
        """Elimina los ultimos `count` documentos de una sesion.

        Ordena por timestamp (ISO 8601) via SQL ORDER BY.
        Docs con mismo timestamp (mismo turno, user+assistant) mantienen
        orden relativo por consistencia de SQLite.
        """
        if count <= 0:
            return
        try:
            rows = self.conn.execute(
                "SELECT rowid, doc_id, timestamp FROM documents "
                "WHERE session_id = ? ORDER BY timestamp ASC",
                (session_id,)
            ).fetchall()

            if not rows:
                return

            to_delete_rowids = [r["rowid"] for r in rows[-count:]] if count < len(rows) else [r["rowid"] for r in rows]

            if to_delete_rowids:
                placeholders = ",".join("?" * len(to_delete_rowids))
                self.conn.execute(
                    f"DELETE FROM documents WHERE rowid IN ({placeholders})",
                    to_delete_rowids
                )
                if self._vec_available:
                    try:
                        self.conn.execute(
                            f"DELETE FROM vec_documents WHERE rowid IN ({placeholders})",
                            to_delete_rowids
                        )
                    except Exception:
                        pass
                self.conn.commit()
        except Exception:
            pass

    # ---- Turnos recientes ----

    def get_recent_turns(self, session_id: str | None = None, limit: int = 5) -> list:
        """Devuelve los ultimos N turnos (user + assistant).

        Cada entrada es un dict con 'turno_id', 'user', 'assistant', 'timestamp'.
        Ordenados por timestamp ascendente (mas antiguo primero).
        """
        try:
            if session_id is not None:
                where = "WHERE session_id = ?"
                params = (session_id,)
            else:
                where = ""
                params = ()

            rows = self.conn.execute(
                f"SELECT turno_id, role, text, timestamp, cwd "
                f"FROM documents {where} ORDER BY timestamp ASC",
                params
            ).fetchall()

            if not rows:
                return []

            # Agrupar por turno_id
            turns = {}
            for row in rows:
                tid = row["turno_id"]
                if tid not in turns:
                    turns[tid] = {
                        "turno_id": tid,
                        "user": "",
                        "assistant": "",
                        "timestamp": row["timestamp"] or "",
                        "cwd": "",
                    }
                if row["role"] == "user":
                    turns[tid]["user"] = row["text"]
                    if row["cwd"]:
                        turns[tid]["cwd"] = row["cwd"]
                    if row["timestamp"]:
                        turns[tid]["timestamp"] = row["timestamp"]
                elif row["role"] == "assistant":
                    turns[tid]["assistant"] = row["text"]

            sorted_turns = sorted(
                turns.values(),
                key=lambda t: t["timestamp"] or "",
                reverse=False
            )
            return sorted_turns[-limit:]
        except Exception:
            return []

    def get_by_mind_node_id(self, mind_node_id: str) -> list:
        """Busca documentos asociados a un nodo de mind.

        Filtra por LIKE en mind_node_ids. Retorna lista de dicts con
        doc_id, document y metadata.
        """
        try:
            pattern = f"%{mind_node_id}%"
            rows = self.conn.execute(
                "SELECT doc_id, text, turno_id, session_id, role, "
                "timestamp, cwd, mind_node_ids "
                "FROM documents WHERE mind_node_ids LIKE ?",
                (pattern,)
            ).fetchall()

            parsed = []
            for row in rows:
                parsed.append({
                    "doc_id": row["doc_id"],
                    "document": row["text"],
                    "metadata": {
                        "turno_id": row["turno_id"],
                        "session_id": row["session_id"],
                        "role": row["role"],
                        "timestamp": row["timestamp"],
                        "cwd": row["cwd"],
                        "mind_node_ids": row["mind_node_ids"] or "",
                    },
                })
            return parsed
        except Exception:
            return []

    # ---- Utilidades ----

    def count(self) -> int:
        """Total de documentos guardados."""
        try:
            row = self.conn.execute("SELECT COUNT(*) as cnt FROM documents").fetchone()
            return row["cnt"] if row else 0
        except Exception:
            return 0

    def delete_session(self, session_id: str):
        """Elimina todos los documentos de una sesion (para nuke)."""
        try:
            rows = self.conn.execute(
                "SELECT rowid FROM documents WHERE session_id = ?",
                (session_id,)
            ).fetchall()
            rowids = [r["rowid"] for r in rows]

            if rowids:
                placeholders = ",".join("?" * len(rowids))
                self.conn.execute(
                    f"DELETE FROM documents WHERE rowid IN ({placeholders})",
                    rowids
                )
                if self._vec_available:
                    try:
                        self.conn.execute(
                            f"DELETE FROM vec_documents WHERE rowid IN ({placeholders})",
                            rowids
                        )
                    except Exception:
                        pass
                self.conn.commit()
        except Exception:
            pass

    def close(self):
        """Cierra la conexion a la base de datos."""
        try:
            self.conn.close()
        except Exception:
            pass
