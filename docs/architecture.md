# Zora — Arquitectura

## Grafo de handlers

Cada hook del CLI dispara un handler en el orquestrador. Si una función no
aparece bajo ningún handler en este grafo, está muerta.

```
SessionStart (scripts/session_start.py)
  └─ handle_session_start()
       ├─ _init_mind()            → mind.hippo (memoria global ~/.mind)
       ├─ _init_storage()         → SQLite + sqlite-vec (data/zora.db)
       ├─ mind.context()          → 8 hechos mas calientes (peso ascendente)
       ├─ storage.get_recent_turns(limit=5)
       │                           → 5 turnos mas recientes (ts ascendente)
       └─ formatea contexto inyectado

BeforeAgent (scripts/before_agent.py)
  └─ handle_before_agent()
       ├─ _init_mind()
       ├─ _init_storage()
       ├─ storage.search(prompt, top_k=SEARCH_TOP_K)
       ├─ _enrich_hits_with_mind()  → join SQLite→mind (type, confidence, weight)
       └─ _format_intuition()
            └─ filtra por SIMILARITY_THRESHOLD (0.4)

AfterAgent (scripts/after_agent.py)
  └─ handle_after_agent()
       ├─ _init_mind()
       ├─ _init_storage()
       ├─ _sync_rewind()           → poda turnos huerfanos (rewind)
       │    ├─ _count_real_turns()
       │    └─ storage.prune_last_by_session()
       ├─ _extract_last_response() → fuente primaria: transcript
       ├─ _infer_type()            → semantic|episodic|procedural|decision
       ├─ mind.hippo.remember()    → nodo en grafo (Sistema 2)
       └─ storage.save(user) + storage.save(assistant)

SessionEnd (scripts/session_end.py)
  └─ handle_session_end()
       ├─ _init_mind()
       └─ mind.dream()             → consolidacion nocturna
```

## Flujo de datos

```
Prompt ──→ BeforeAgent ──→ [intuicion semantica inyectada]
                              │
                         DeepSeek CLI procesa
                              │
           AfterAgent ←──── respuesta
              │
              ├──→ mind.hippo.remember()  ──→ grafo tipado (S2)
              └──→ storage.save()         ──→ embeddings (S1)

SessionStart ──→ mind.context() + storage.get_recent_turns()
                    │
                    └──→ [contexto inyectado en siguiente sesion]
```

## Capas de memoria

| Capa | Sistema | Backend | Qué guarda | Orden en prompt |
|---|---|---|---|---|
| Hechos calientes | S2 (mind) | Grafo tipado | 8 hechos mas relevantes | peso ascendente |
| Turnos recientes | S1 (SQLite) | sqlite-vec 384d | Ultimos 5 turnos | ts ascendente |
| Intuicion | S1 (SQLite) | vec_distance_cosine | Hits semanticamente cercanos | distancia ↓ |
| Cortex | S2 (mind) | Archivos .md | Temas consolidados (dream) | alfabetico |

## Schema SQLite

```sql
-- Tabla principal de documentos
CREATE TABLE documents (
    rowid       INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id      TEXT UNIQUE NOT NULL,   -- {session_id}_{turno_id}_{role}
    turno_id    TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    role        TEXT NOT NULL,          -- "user" | "assistant"
    text        TEXT NOT NULL,
    timestamp   TEXT DEFAULT '',        -- ISO 8601
    cwd         TEXT DEFAULT '',
    mind_node_ids TEXT DEFAULT ''       -- "node1,node2"
);

-- Tabla virtual de vectores (sqlite-vec)
CREATE VIRTUAL TABLE vec_documents USING vec0(
    embedding float[384]
);
-- vec_documents.rowid = documents.rowid (1:1)
```

## Relación bidireccional SQLite ↔ mind

```
Escritura:
  mind.hippo.remember()  →  node_id
  storage.save(mind_node_ids=[node_id])  →  doc_id

Lectura:
  storage.search() / storage.get_recent_turns()  ──┐
  _enrich_hits_with_mind(hits, mind)              ├── join en Python
    └── mind.hippo.nodes[node_id] → type, weight  ──┘
```
