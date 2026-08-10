# Zora v3.5.0 — Memoria cognitiva dual para DeepSeek CLI

Zora es una extensión RAG (Retrieval-Augmented Generation) que implementa dos
sistemas de memoria paralelos, modelados sobre la distinción entre memoria
episódica, procedimental y semántica.

La idea es sencilla: hacer que el agente recuerde qué se dijo y dónde se dijo,
usando inyección de contexto con recuperación de turnos anteriores.

## Arquitectura

El sistema combina dos motores de recuperación independientes unidos por un
puente ligero (`mind_node_ids`):

- **SQLite + sqlite-vec**: fastembed (paraphrase-multilingual-MiniLM-L12-v2,
  384d, ~50 lenguajes). Almacenamiento y búsqueda de turnos completos por
  similitud coseno nativa en SQL. Memoria episódica (Sistema 1).
- **mind.py**: Grafo tipado en stdlib. Almacenamiento de hechos estructurados
  con tipos (procedural, decision, episodic, semantic). Memoria procedimental
  (Sistema 2).

Ambos sistemas persisten en disco y mantienen una relación bidireccional a
través de `mind_node_ids` en la tabla `documents`.

## Dependencias

```
fastembed>=0.8.0       # Embeddings locales ONNX (sin PyTorch)
sqlite-vec>=0.1.0      # Búsqueda vectorial nativa en SQLite
mind.py (Da7-Tech)     # Grafo tipado de hechos
```

No requiere chromadb. No requiere servicios externos.

## Ciclo de handlers

La extensión responde a cuatro hooks del ciclo de vida de DeepSeek CLI:

### SessionStart

Ejecutado una vez al inicio de la sesión. Recupera:

- Los 8 hechos con mayor peso desde `mind.context()`
- Los 5 turnos más recientes (cross-session) desde SQLite

Ambos conjuntos se inyectan como contexto adicional en el prompt inicial.

### BeforeAgent

Ejecutado antes de cada interacción del agente. Toma el prompt del usuario y:

- Recupera turnos semánticamente similares desde SQLite (`vec_distance_cosine`,
  umbral >0.4 coseno)
- Enriquece los resultados con metadatos de mind mediante join por `mind_node_ids`
- Inyecta los resultados como contexto adicional

### AfterAgent

Ejecutado después de cada interacción. Toma el prompt y la respuesta del agente y:

- Crea un nodo en mind con tipo inferido (decision, procedural, episodic) y
  confianza 0.6
- Guarda el turno completo en SQLite con referencia al `mind_node_id` generado
- Si el transcript fue truncado por un rewind del usuario, poda SQLite
  cronológicamente

### SessionEnd

Ejecutado al finalizar la sesión. Ejecuta `mind.dream()` para consolidación
determinística basada en la curva de Ebbinghaus.

## Formato de inyección

Las tres secciones inyectadas comparten una estructura unificada:

```
[id][tipo] @ proyecto (timestamp) user: prompt
  ↳ assistant: respuesta
```

Campos:

- **id**: mind node_id o turno_id (identificador único)
- **tipo**: mind node.type (procedural, decision, episodic; omite semantic)
- **proyecto**: metadata.cwd (últimos 2 componentes de la ruta)
- **timestamp**: mind.created o timestamp ISO 8601

## Schema SQLite

```sql
CREATE TABLE documents (
    rowid       INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id      TEXT UNIQUE NOT NULL,   -- {session_id}_{turno_id}_{role}
    turno_id    TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    role        TEXT NOT NULL,
    text        TEXT NOT NULL,
    timestamp   TEXT DEFAULT '',
    cwd         TEXT DEFAULT '',
    mind_node_ids TEXT DEFAULT ''
);

CREATE VIRTUAL TABLE vec_documents USING vec0(
    embedding float[384]
);
```

## Ordenamiento

Todos los resultados se ordenan por timestamp ISO 8601:

- Hechos calientes: ascendente (menor peso primero, mayor al final)
- Turnos recientes: ascendente (más antiguo primero)
- Rewind: `prune_last_by_session()` con `ORDER BY timestamp`

El orden ascendente coloca el contexto más relevante en la zona de recencia del
prompt, donde el LLM le da mayor peso.

## Recuperación robusta

Tres capas de recuperación en `mind.hippo.remember()`:

1. Intento directo de guardado en mind
2. Reintento inmediato si el primero falla
3. Recuperación inversa: si SQLite ya guardó pero mind falló,
   `link_mind_node()` cose la conexión

## Instalación

```bash
cd Zora/
bash setup.sh
```

El script crea `.venv`, instala dependencias, descarga `mind.py` desde Da7-Tech,
y enlaza la extensión en `~/.deepseek/extensions/zora-memory`.

## Reset

```bash
python3 Zora/scripts/nuke.py
```

Elimina `~/.mind/`, `data/zora.db`, `data/chroma_data` (legacy), y limpia
vestigios del transformer daemon (PID, socket, logs, procesos zombie, WAL/SHM).
Se recrean en la próxima sesión.

## Estructura

```
Zora/
├── gemini-extension.json
├── hooks/hooks.json
├── lib/
│   ├── config.py
│   ├── orquestrator.py
│   ├── sqlite_memory.py
│   └── mind/
│       └── mind.py
├── scripts/
│   ├── session_start.py
│   ├── before_agent.py
│   ├── after_agent.py
│   ├── session_end.py
│   └── nuke.py
└── data/
    └── zora.db
```

Créditos a sluirsr por crear DeepSeek CLI, a Da7-Tech por mind.py, y a
mnemosyne-oss por la inspiración con sqlite-vec.
