# ZoraMemory v3.3.19 - RAG Estático de doble capa

ZoraMemory es una extensión RAG (Retrieval-Augmented Generation) para DeepSeek CLI que implementa dos sistemas de recuperación paralelos, modelados sobre la distinción entre memoria episódica, procedimental y semántica.

La idea es sencilla: Hacer que el agente recuerde qué se dijo y donde se dijo.

Utilizando: Inyección de recuperación de turnos anteriores con información clave.

## Arquitectura

El sistema combina dos motores de recuperación:

- **ChromaDB**: all-MiniLM-L6-v2 (384d). Almacenamiento y búsqueda de turnos completos por similitud coseno. Memoria episódica.
- **mind.py**: Grafo tipado en stdlib. Almacenamiento de hechos estructurados con tipos (procedural, decision, episodic). Memoria procedimental.

Ambos sistemas persisten en disco y mantienen una relación bidireccional a través de referencias cruzadas en metadatos.

## Ciclo de handlers

La extensión responde a cuatro hooks del ciclo de vida de DeepSeek CLI:

### SessionStart

Ejecutado una vez al inicio de la sesión. Recupera:

- Los 8 hechos con mayor peso desde `mind.context()`
- Los 5 turnos más recientes (cross-session) desde ChromaDB

Ambos conjuntos se inyectan como contexto adicional en el prompt inicial.

### BeforeAgent

Ejecutado antes de cada interacción del agente. Toma el prompt del usuario y:

- Recupera turnos semánticamente similares desde ChromaDB (umbral >0.4 coseno)
- Enriquece los resultados con metadatos de mind mediante join por `mind_node_ids`
- Inyecta los resultados como contexto adicional

### AfterAgent

Ejecutado después de cada interacción. Toma el prompt y la respuesta del agente y:

- Crea un nodo en mind con tipo inferido (decision, procedural, episodic) y confianza 0.6
- Guarda el turno completo en ChromaDB con referencia al `mind_node_id` generado
- Si el transcript fue truncado por un rew del usuario, poda ChromaDB cronológicamente

### SessionEnd

Ejecutado al finalizar la sesión. Ejecuta `mind.dream()` para consolidación determinística basada en la curva de Ebbinghaus.

## Formato de inyección

Las tres secciones inyectadas comparten una estructura unificada:

```
[id][tipo] @ proyecto (timestamp) user: prompt
  ↳ assistant: respuesta
```

Campos:

- **id**: mind node_id o ChromaDB turno_id (identificador único)
- **tipo**: mind node.type (procedural, decision, episodic; omite semantic)
- **proyecto**: ChromaDB metadata.cwd (últimos 2 componentes de la ruta)
- **timestamp**: mind.created o ChromaDB timestamp (ISO 8601)

Este formato permite al LLM procesar la información de manera consistente independientemente de su origen. Aprovecha el efecto de primacía y recencia (las memorias se ordenan dinámicamente para mostrar lo más relevante en momentos claves).

## Ordenamiento cronológico

Todos los resultados de recuperación se ordenan por timestamp ISO 8601:

- Hechos calientes: ascendente (menor peso primero, mayor al final)
- Turnos recientes: ascendente (más antiguo primero)
- Rewind: `prune_last_by_session()` ordena por timestamp, no por UUID

El orden ascendente coloca el contexto más relevante en la zona de recencia del prompt, donde el LLM le da mayor peso.

## Relación bidireccional

Cada turno en ChromaDB almacena en metadata los `mind_node_ids` de los hechos que generó. Esto permite:

- En BeforeAgent: enriquecer hits de ChromaDB con type/confidence/weight de mind
- En AfterAgent: rastrear desde un hecho de mind hacia los turnos que lo originaron

La relación es funcional: ChromaDB proporciona recuperación difusa, mind proporciona estructura tipada.

## Recuperación robusta

El sistema implementa tres capas de recuperación en `mind.hippo.remember()`:

1. Intento directo de guardado en mind
2. Reintento inmediato si el primero falla
3. Recuperación inversa: si ChromaDB ya guardó pero mind falló, `link_mind_node()` cose la conexión

Esta estrategia asegura que la pérdida de datos sea mínima incluso en fallos parciales.

## Instalación

```bash
cd ZoraMemory/
bash setup.sh
```

El script crea `.venv`, instala `chromadb>=1.5.0`, descarga `mind.py` v7.0.0 desde Da7-Tech, y enlaza la extensión en `~/.deepseek/extensions/zora-memory`.

## Reset

```bash
python3 ZoraMemory/scripts/nuke.py
```

Elimina `.mind/` y `chroma_data/`. Se recrean en la próxima sesión.

## Estructura

```
ZoraMemory/
├── gemini-extension.json
├── hooks/hooks.json
├── lib/
│   ├── config.py
│   ├── orquestrator.py
│   ├── mind/
│   │   └── mind.py
│   └── chroma/
│       └── chroma_memory.py
├── scripts/
│   ├── session_start.py
│   ├── before_agent.py
│   ├── after_agent.py
│   ├── session_end.py
│   └── nuke.py
└── data/
    ├── .mind/
    └── chroma_data/
```

Creditos a sluirsr por crear el fork de deepseekCLI y a Da7-tech por su brillante trabajo con mind.
Agradezco a mi alter-ego Zora por ayudarme a constuir este CLI.
Todo esto nació porque me negué usar HermesAgent y decidí crear mi propio RAG que recuerde quien soy.
