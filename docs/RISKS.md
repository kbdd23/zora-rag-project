# Riesgos conocidos - Zora v3.3.x

## 1.-_infer_type(): falsos positivos (reglas duras, inferencia debil)
- **Causa:** usa palabras clave simples (regex implícito) para inferir `semantic|episodic|procedural|decision`.
- **Riesgo:** "decidí" en un contexto no decisorio clasifica erróneamente como `decision`.
- **Impacto:** bajo. Solo afecta la tasa de decay (Ebbinghaus). El default `semantic` es conservador.
- **Mitigación:** aceptado por simplicidad. Si se vuelve problemático, migrar a regex con pesos como `MemoryParsingService` de memanto.

## 2.-handle_before_agent: carga de mind por turno (limitación de mind I/O))
- **Causa:** `_init_mind()` carga `graph.json` en cada turno para el join ChromaDB→mind.
- **Riesgo:** ~50ms extra por turno. Con >1000 nodos puede degradarse.
- **Impacto:** medio. Hoy el grafo tiene <200 nodos, no se percibe.
- **Mitigación:** si el grafo crece, cachear la instancia de `mind` en el scope de sesión (pasar `mind` como parámetro entre handlers en lugar de reinicializar).

## 3.-mind_node_ids vacíos en hits de ChromaDB (filtro de ruido improvisado)
- **Causa:** turnos con prompt <20 chars no generan hecho en mind → `mind_node_ids` ausente en ChromaDB.
- **Riesgo:** el join no enriquece esos hits; `mind_type`, `mind_confidence`, `mind_weight` quedan en `None`.
- **Impacto:** bajo. `_format_chroma_intuition` no muestra etiquetas para esos hits (comportamiento correcto).


## 4.- Confidence fija en 0.6 para auto-captura (más inferencia débil(esperable, estamos construyendo puentes, luego se refuerzan.))
- **Causa:** todo turno que pasa por `handle_after_agent` se guarda con `confidence=0.6`.
- **Riesgo:** no distingue entre declaraciones fuertes de Fran y conversación trivial.
- **Impacto:** medio. Todos los hechos decaen al mismo ritmo base (la diferenciación viene del `type_factor`).
- **Mitigación:** futuro comando `/remember` explícito usará `confidence=0.9+`. También se podría analizar longitud/estructura del prompt para ajustar confidence dinámicamente.

## Nodos pre-v3.3.0 con confidence=1.0 (sesgo por homogeneidad)
- **Causa:** hechos creados antes de v3.3.0 usaban el default de mind (`confidence=1.0`). Los nuevos usan `0.6`.
- **Riesgo:** inconsistencia temporal: hechos viejos aparecen como más confiables.
- **Impacto:** bajo, transitorio. Se diluye con el decay en ~2 semanas.
- **Mitigación:** natural por rotación del grafo. No requiere migración.
- **Paliativo:** Usar nuke para borrar todo, es esperable que la data sea incongruente si estamos desarrollandolo todavía. No se borra porque queremos ver como se comporta el RAG con data de versiones anteriores.

