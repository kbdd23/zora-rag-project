# Zora v3.3.8 — Memoria cognitiva dual

Tres capas de memoria para DeepSeek CLI, modeladas sobre psicología cognitiva.

| Capa | Sistema | Tipo | Tecnología 
|---|---|---|---|---|
| Memoria activa | S2 (mind) | **Procedimental** | `mind.py` v7.0.0, grafo tipado 
| Turnos recientes | S1 (ChromaDB) | **Episódica** | ChromaDB, 384d embeddings | 
| Intuición | S1 (ChromaDB) | **Semántica** | ChromaDB, similitud coseno 

## Metáfora biológica

| Módulo | Analogía | Tecnología | Función |
|---|---|---|---|
| `mind` | Corteza prefrontal | `mind.py` (Da7-Tech, stdlib) | Hechos tipados, decisiones, consolidación. Sistema 2. |
| `ChromaDB` | Hipocampo | ChromaDB (all-MiniLM-L6-v2, 384d) | Turnos como vectores, búsqueda semántica difusa. Sistema 1. |
| `Orquestrador` | Tálamo | `orquestrator.py` | Recibe hooks del CLI, consulta ambos sistemas, fusiona, inyecta. |

## Anatomía unificada de inyección

Las 3 secciones comparten la misma estructura visual:

```
- [id][tipo] @ proyecto (YYYY-MM-DDTHH:MM) user: ...
  ↳ assistant: ...
```

| Elemento | Fuente | Ejemplo |
|---|---|---|
| `[id]` | mind node_id / ChromaDB turno_id | `e73d2b59` |
| `[tipo]` | mind node.type (solo si ≠ semantic) | `[procedural]` |
| `@ proyecto` | ChromaDB metadata.cwd (últimos 2 componentes) | `@ ZoraProject/03_Zora` |
| `(timestamp)` | mind node.created / ChromaDB metadata.timestamp | `(2026-08-06T22:09)` |
| `user:` | Texto del prompt | |
| `↳ assistant:` | Respuesta del agente (línea separada) | |
| `(peso: X.XX)` | mind node.weight | Solo en Memoria activa |

La Intuición agrega `Hechos asociados: {mind_node_ids}` como puente de trazabilidad.

## Flujo de inyección

```
SessionStart (una vez)
  ├── mind.context()        → 8 hechos más calientes (procedimental)
  ├── chroma.get_recent()   → últimos 5 turnos (episódica)
  └── mind.cortex           → temas consolidados

BeforeAgent (cada turno)
  └── chroma.search()       → turnos similares >0.4 coseno (semántica)
      └── join mind         → enriquecer con type, weight, confidence

AfterAgent (cada turno)
  ├── mind.remember()       → crea nodo con type + confidence
  └── chroma.save()         → guarda turno + mind_node_ids

SessionEnd
  └── mind.dream()          → consolidación Ebbinghaus
```

## Hechos asociados — el puente

Cada turno en ChromaDB guarda en metadata los `mind_node_ids` del hecho que generó. Esto permite:

```
Intuición difusa ("esto se parece a...")
        │
        └── mind_node_ids ──→ Hecho procedimental ("esto fue una decisión")
```

Comportamiento esperado: el agente no solo recuerda *qué pasó*, sino *qué "aprendió de eso"*.

## Instalación

```bash
cd Zora/
bash setup.sh
```

Esto crea `.venv/`, instala `chromadb>=1.5.0`, descarga `mind.py` v7.0.0, y enlaza la extensión en `~/.deepseek/extensions/zora-memory`.

## Resetear

```bash
python3 Zora/scripts/nuke.py
```

Elimina `.mind/` y `chroma_data/`. Se recrean en la próxima sesión.

## Estructura

```
Zora/
├── gemini-extension.json
├── hooks/hooks.json
├── lib/
│   ├── config.py
│   ├── orquestrator.py
│   ├── mind/mind.py
│   └── chroma/chroma_memory.py
├── scripts/
│   ├── session_start.py
│   ├── before_agent.py
│   ├── after_agent.py
│   ├── session_end.py
│   └── nuke.py
└── data/
    └── chroma_data/
```
