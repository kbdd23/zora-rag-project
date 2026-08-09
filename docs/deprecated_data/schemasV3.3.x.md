Schemas 3.3.x

ChromaDb es una base de datos vectoriales que se usa para busqueda semántica, actualmente guarda la siguiente data:

chroma_id = {session_id}_{turno_id}_{role}
Cada documento(turno) = document, embedding, {turno_id, session_id, role, ts, cwd, mind_ids}

mind.py tiene su propio sistema de almacenamiento, basado en grafos. entrega tipo, peso, etc.