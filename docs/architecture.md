# Zora — Arquitectura

## Grafo de handlers

Cada hook del CLI dispara un handler en el orquestrador. Si una función no
aparece bajo ningún handler en este grafo, está muerta.

```
SessionStart (scripts/session_start.py)
  └─ handle_session_start()
       ├─ _init_mind()            → mind.hippo (memoria global ~/.mind)
       ├─ _init_chroma()          → ChromaDB (data/chroma_data/)
       ├─ mind.context()          → 8 hechos mas calientes (peso ascendente)
       ├─ chroma.get_recent_turns(limit=5)
       │                           → 5 turnos mas recientes (ts ascendente)
       └─ formatea contexto inyectado

BeforeAgent (scripts/before_agent.py)
  └─ handle_before_agent()
       ├─ _init_mind()
       ├─ _init_chroma()
       ├─ chroma.search(prompt, top_k=5)
       ├─ _enrich_hits_with_mind()  → join ChromaDB→mind (type, confidence, weight)
       └─ _format_chroma_intuition()
            └─ filtra por CHROMA_SIMILARITY_THRESHOLD (0.4)

AfterAgent (scripts/after_agent.py)
  └─ handle_after_agent()
       ├─ _init_mind()
       ├─ _init_chroma()
       ├─ _sync_rewind()           → poda turnos huerfanos (rewind)
       │    ├─ _count_real_turns()
       │    └─ chroma.prune_last_by_session()
       ├─ _extract_last_response() → fuente primaria: transcript
       ├─ _infer_type()            → semantic|episodic|procedural|decision
       ├─ mind.hippo.remember()    → nodo en grafo (Sistema 2)
       └─ chroma.save(user) + chroma.save(assistant)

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
              └──→ chroma.save()          ──→ embeddings (S1)

SessionStart ──→ mind.context() + chroma.get_recent_turns()
                    │
                    └──→ [contexto inyectado en siguiente sesion]
```

## Capas de memoria

| Capa | Sistema | Backend | Qué guarda | Orden en prompt |
|---|---|---|---|---|
| Hechos calientes | S2 (mind) | Grafo tipado | 8 hechos mas relevantes | peso ascendente |
| Turnos recientes | S1 (ChromaDB) | Embeddings 384d | Ultimos 5 turnos | ts ascendente |
| Intuicion | S1 (ChromaDB) | Similitud coseno | Hits semanticamente cercanos | distancia ↓ |
| Cortex | S2 (mind) | Archivos .md | Temas consolidados (dream) | alfabetico |
