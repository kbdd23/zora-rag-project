# Riesgos conocidos - Zora v3.4.x

## 1.- get_recent_turns(session_id=None): full scan sin límite (regresión de rendimiento latente)
- **Causa:** cuando `session_id=None`, la query `SELECT ... FROM documents ORDER BY timestamp ASC` recorre TODOS los documentos de todas las sesiones. No hay `LIMIT` ni paginación a nivel SQL.
- **Riesgo:** con 10k+ docs, el agrupamiento en Python (`turns = {}`) + el sort consumen O(n) memoria y CPU cada vez que se inyecta contexto (SessionStart). Hoy con <1k docs es imperceptible.
- **Impacto:** bajo hoy, crecerá linealmente con el uso.
- **Mitigación:** agregar `LIMIT` en SQL (ej: `LIMIT 100`) antes del agrupamiento, o usar una subquery con `MAX(timestamp) GROUP BY turno_id`. El viejo ChromaDB también hacía `collection.get()` sin límite — esto es herencia, no regresión.

## 2.- ~~Dependencia residual de chromadb para embeddings~~ [MITIGADO v3.4.0]
- **Causa:** `SQLiteMemory` usaba `chromadb.utils.embedding_functions.DefaultEmbeddingFunction`.
- **Mitigación aplicada:** migrado a `fastembed` (ONNX, all-MiniLM-L6-v2, 384d). ChromaDB ya no es dependencia.

# Riesgos conocidos - Zora v3.3.x (heredados)

## 1.-_infer_type(): falsos positivos (reglas duras, inferencia debil)
- **Causa:** usa palabras clave simples (regex implícito) para inferir `semantic|episodic|procedural|decision`.
- **Riesgo:** "decidí" en un contexto no decisorio clasifica erróneamente como `decision`.
- **Impacto:** bajo. Solo afecta la tasa de decay (Ebbinghaus). El default `semantic` es conservador.
- **Mitigación:** aceptado por simplicidad. Si se vuelve problemático, migrar a regex con pesos como `MemoryParsingService` de memanto.

## 2.-handle_before_agent: carga de mind por turno (limitación de mind I/O)
- **Causa:** `_init_mind()` carga `graph.json` en cada turno para el join SQLite→mind.
- **Riesgo:** ~50ms extra por turno. Con >1000 nodos puede degradarse.
- **Impacto:** medio. Hoy el grafo tiene <200 nodos, no se percibe.
- **Mitigación:** si el grafo crece, cachear la instancia de `mind` en el scope de sesión (pasar `mind` como parámetro entre handlers en lugar de reinicializar).

## 3.-mind_node_ids vacíos en hits de SQLite (filtro de ruido improvisado)
- **Causa:** turnos con prompt <20 chars no generan hecho en mind → `mind_node_ids` ausente en SQLite.
- **Riesgo:** el join no enriquece esos hits; `mind_type`, `mind_confidence`, `mind_weight` quedan en `None`.
- **Impacto:** bajo. `_format_intuition` no muestra etiquetas para esos hits (comportamiento correcto).

## 4.- Confidence fija en 0.6 para auto-captura (más inferencia débil)
- **Causa:** todo turno que pasa por `handle_after_agent` se guarda con `confidence=0.6`.
- **Riesgo:** no distingue entre declaraciones fuertes de Fran y conversación trivial.
- **Impacto:** medio. Todos los hechos decaen al mismo ritmo base (la diferenciación viene del `type_factor`).
- **Mitigación:** futuro comando `/remember` explícito usará `confidence=0.9+`. También se podría analizar longitud/estructura del prompt para ajustar confidence dinámicamente.

## 5.- Nodos pre-v3.3.0 con confidence=1.0 (sesgo por homogeneidad) [MITIGADO v3.4.0] (se borró todo ya entendimos que lo del confidence es algo en trabajo.)
- **Causa:** hechos creados antes de v3.3.0 usaban el default de mind (`confidence=1.0`). Los nuevos usan `0.6`.
- **Riesgo:** inconsistencia temporal: hechos viejos aparecen como más confiables.
- **Impacto:** bajo, transitorio. Se diluye con el decay en ~2 semanas.
- **Mitigación:** natural por rotación del grafo. No requiere migración.
- **Paliativo:** Usar nuke para borrar todo. Se hizo nuke durante migración v3.3→v3.4.


