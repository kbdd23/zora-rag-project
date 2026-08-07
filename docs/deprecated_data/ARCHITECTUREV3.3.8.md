# Zora v3.3.8 — Documentación de Arquitectura

## Visión general

Zora implementa un modelo de memoria cognitiva de 3 capas inspirado en la
psicología cognitiva. No es un simple log: cada capa tiene su propio sistema
de almacenamiento, recuperación y propósito.

| Capa | Sistema | Tipo de memoria | Módulo | Gatillo |
|---|---|---|---|---|
| Memoria activa | S2 | Procedimental | `mind.py` (grafo tipado) | SessionStart — siempre |
| Turnos recientes | S1 | Episódica | `ChromaDB` (embeddings) | SessionStart — si hay turnos |
| Intuición | S1 | Semántica | `ChromaDB` (similitud coseno) | BeforeAgent — si hay match >0.4 |

## Principios de diseño

1. **Cada capa hace una sola cosa.** mind no guarda turnos. ChromaDB no razona.
2. **Join, no duplicación.** `cwd` vive en ChromaDB, `type` vive en mind.
   El orquestrador hace join en tiempo de inyección.
3. **Nada se borra.** mind archiva. ChromaDB acumula. La búsqueda mejora con más datos.
4. **Stdout es solo JSON.** mind imprime a stdout por diseño. Zora lo suprime
   con `redirect_stdout` para cumplir el contrato de hooks de DeepSeek CLI.
5. **Offline-first.** mind es stdlib puro. ChromaDB usa all-MiniLM-L6-v2 local.

## Flujo de datos detallado

```
DeepSeek CLI
    │
    ├── SessionStart
    │     handle_session_start()
    │       ├── mind.context(as_json=True)     → top 8 hechos (procedimental)
    │       │     └── join ChromaDB            → cwd del proyecto
    │       │     └── join mind.hippo.nodes    → type, weight, created
    │       ├── chroma.get_recent_turns()      → últimos 5 turnos (episódica)
    │       │     └── join mind.hippo.nodes    → type, weight
    │       └── mind.cortex                    → temas consolidados
    │
    ├── BeforeAgent (cada turno)
    │     handle_before_agent()
    │       ├── chroma.search(prompt)          → top-K similitud coseno
    │       ├── enriquecer con pair_document   → respuesta del assistant
    │       ├── _enrich_hits_with_mind()       → type, confidence, weight
    │       └── _format_chroma_intuition()     → filtrar distancia < 0.6
    │           (similitud > 0.4 = "alta")
    │
    ├── AfterAgent (cada turno)
    │     handle_after_agent()
    │       ├── _infer_type(prompt)            → semantic|procedural|decision|episodic
    │       ├── mind.hippo.remember()          → nodo con type + confidence=0.6
    │       └── chroma.save(user + assistant)  → turno con mind_node_ids
    │
    └── SessionEnd
          handle_session_end()
            └── mind.dream()                   → consolidación Ebbinghaus
```

## Las 3 capas en detalle

### 1. Memoria activa — Procedimental (S2)

**Fuente:** `mind.hippo.nodes` — grafo tipado con ~174 nodos.

**Qué guarda:** Hechos destilados de cada turno. No transcripciones, sino
síntesis: `"user: {prompt} | assistant: {respuesta}"`. Cada nodo tiene:

| Campo | Ejemplo | Origen |
|---|---|---|
| `type` | `semantic`, `procedural`, `decision`, `episodic` | `_infer_type()` por palabras clave |
| `confidence` | `0.6` (nuevos), `1.0` (pre-v3.3.0) | `handle_after_agent` |
| `weight` | `0.05` a `1.00` | Decay Ebbinghaus + boost por acceso |
| `created` | `2026-08-06T22:09:...` | mind |
| `source_trust` | `user` | `handle_after_agent` |
| `scope` | `project` | `handle_after_agent` |

**Cómo se inyecta:** `mind.context(as_json=True)` → top 8 por weight ×
access_count × last_accessed. El orquestrador enriquece cada hecho con:

- `cwd` desde ChromaDB (`get_by_mind_node_id`)
- `type`, `weight`, `created` desde el nodo mind

**Anatomía:**
```
- [e73d2b59][procedural] @ ZoraProject/03_Zora (2026-08-06T22:09) user: ... (peso: 1.00)
  ↳ assistant: ...
```

### 2. Turnos recientes — Episódica (S1)

**Fuente:** `ChromaDB` — colección `zora_turns`, ~371 documentos.

**Qué guarda:** Transcripción cruda de cada turno (user + assistant) con
embedding all-MiniLM-L6-v2 (384d). Metadata incluye `turno_id`, `session_id`,
`role`, `timestamp`, `cwd`, `mind_node_ids`.

**Cómo se inyecta:** `chroma.get_recent_turns(session_id, limit=5)`.
Agrupa user + assistant por `turno_id`. Para cada turno, busca el nodo mind
asociado vía `mind_node_ids` → extrae `type` y `weight`.

**Anatomía:**
```
- [abc123][procedural] @ ZoraProject/03_Zora (2026-08-06T22:09) user: ...
  ↳ assistant: ...
```

### 3. Intuición — Semántica (S1)

**Fuente:** `ChromaDB` — misma colección, búsqueda por similitud coseno.

**Qué busca:** Turnos cuyo embedding tenga distancia coseno < 0.6
(similitud > 0.4) respecto al prompt actual. Busca por *significado*, no por
palabras clave.

**Cómo se inyecta:** `chroma.search(prompt, top_k=5)` → filtra por distancia.
Cada hit se enriquece con:
- `pair_document`: la respuesta del assistant (búsqueda inversa en ChromaDB)
- `mind_type`, `mind_weight`: join al nodo mind vía `mind_node_ids`

**Anatomía:**
```
- [user][procedural] @ ZoraProject/03_Zora (2026-08-06T18:11) vale, corrige...
  ↳ [assistant] Tres correcciones aplicadas...
  Hechos asociados: 961773dc3d64
```

## Relación bidireccional ChromaDB ↔ mind

El puente entre S1 y S2 es `mind_node_ids`:

```
AfterAgent:
  mind.remember() → node_id: "961773dc3d64"
  chroma.save(mind_node_ids=["961773dc3d64"])

SessionStart / BeforeAgent:
  chroma.get_recent_turns()  ──┐
  chroma.search()             ──┤
                                │
  ┌─────────────────────────────┘
  │  metadata.mind_node_ids = "961773dc3d64"
  │
  ├── mind.hippo.nodes["961773dc3d64"].type → "procedural"
  ├── mind.hippo.nodes["961773dc3d64"].weight → 0.85
  └── chroma.get_by_mind_node_id("961773dc3d64") → cwd

Resultado: un recuerdo semántico difuso se enlaza con el hecho
procedimental que lo generó.
```

**Métodos involucrados:**

| Método | Dirección | Uso |
|---|---|---|
| `chroma.save(mind_node_ids=[...])` | S2 → S1 | Guardar referencia al crear turno |
| `chroma.get_by_mind_node_id(id)` | S1 → S2 | Hechos calientes: obtener cwd |
| `_enrich_hits_with_mind(hits, mind)` | S1 → S2 | Intuición: type + weight |
| Join manual en SessionStart | S1 → S2 | Turnos recientes: type + weight |

## Join de datos en tiempo de inyección

Para no duplicar datos entre mind y ChromaDB, el orquestrador hace join
en cada inyección:

| Dato | Fuente primaria | Se une en |
|---|---|---|
| `type` | mind node | Hechos calientes, Turnos recientes, Intuición |
| `confidence` | mind node | (disponible, no mostrado aún) |
| `weight` | mind node | Hechos calientes, Turnos recientes, Intuición |
| `cwd` | ChromaDB metadata | Hechos calientes, Turnos recientes, Intuición |
| `created` | mind node | Hechos calientes |
| `timestamp` | ChromaDB metadata | Turnos recientes, Intuición |

## Umbrales

Definidos en `lib/config.py`:

| Constante | Valor | Propósito |
|---|---|---|
| `CHROMA_SIMILARITY_THRESHOLD` | `0.4` | Similitud coseno mínima para inyectar Intuición |
| `CHROMA_TOP_K` | `5` | Resultados máximos de ChromaDB por búsqueda |
| `MIND_TOP_K` | `5` | Resultados máximos de mind (no usado actualmente) |

El filtro de Intuición usa `distance < (1.0 - threshold)` → distancia < 0.6.

## Estructura de archivos

```
Zora/
├── gemini-extension.json        # v3.3.8
├── CHANGELOG.txt
├── requirements.txt             # chromadb>=1.5.0
├── setup.sh
├── hooks/hooks.json             # 4 hooks registrados
├── lib/
│   ├── config.py                # Thresholds y paths
│   ├── orquestrator.py          # Tálamo: handlers + formato + join
│   ├── mind/mind.py             # Da7-Tech v7.0.0 (stdlib, ~7800 loc)
│   └── chroma/chroma_memory.py  # Wrapper ChromaDB (save, search, link, get_recent, get_by_mind_node_id)
├── scripts/
│   ├── session_start.py
│   ├── before_agent.py
│   ├── after_agent.py
│   ├── session_end.py
│   └── nuke.py
└── data/
    └── chroma_data/
```

La memoria mind vive en `~/.mind/` (global unificada, no en el workspace).

## Variables de entorno

| Variable | Uso |
|---|---|
| `MIND_SESSION` | mind lo usa para trazabilidad (journal). Zora la setea desde `session_id`. |

## Contrato de hooks

Cada script recibe JSON por stdin y emite JSON por stdout. Logs van a stderr.

### SessionStart
- **Input:** `{session_id, source, cwd, ...}`
- **Output:** `{hookSpecificOutput: {additionalContext: "..."}}`

### BeforeAgent
- **Input:** `{session_id, prompt, cwd, ...}`
- **Output:** `{hookSpecificOutput: {additionalContext: "..."}}`

### AfterAgent
- **Input:** `{session_id, prompt, prompt_response, cwd, transcript_path?, ...}`
- **Output:** `{systemMessage: "..."}`

### SessionEnd
- **Input:** `{session_id, cwd, ...}`
- **Output:** `{systemMessage: "..."}` (best-effort, CLI no espera)

## Limitaciones conocidas

Ver `docs/RISKS.md` para el registro completo. Las principales:

- **_infer_type() débil:** 93/94 hechos en agosto son `semantic`. Las palabras
  clave casi nunca aciertan `decision` o `episodic`.
- **Confianza inconsistente:** nodos pre-v3.3.0 tienen confidence=1.0, nuevos 0.6.
- **Cortex no se inyecta completo:** solo se listan los nombres de archivo.
- **$contains no disponible en ChromaDB:** `get_by_mind_node_id()` usa filtro
  manual en Python (371 docs, sin impacto de rendimiento).

## Referencias

- [mind v7.0.0](https://github.com/Da7-Tech/mind) — Da7-Tech
- [DeepSeek CLI](https://github.com/sluisr-dev/deepseek-cli) — sluisr
- [ChromaDB](https://docs.trychroma.com/) — embedding database
