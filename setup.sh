#!/usr/bin/env bash
# ============================================================
# Zora v3.4 — Instalador
# ============================================================
# Crea venv, instala fastembed + sqlite-vec, verifica mind.py, enlaza extension.
# Uso: bash setup.sh
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
EXTENSION_NAME="zora-memory"
DEEPSEEK_EXTENSIONS_DIR="${HOME}/.deepseek/extensions"
MIND_VERSION="7.0.0"
MIND_URL="https://raw.githubusercontent.com/Da7-Tech/mind/v${MIND_VERSION}/mind.py"
MIND_SHA256="45b44e8d6f0ecec62573d8fd1ca35ad48afbc735d39711d5fec74ddd762a6e34"

echo "=============================================="
echo " Zora v3.5 — Instalador"
echo "=============================================="
echo ""

# ---- 1. Verificar Python ----
echo "[1/5] Verificando Python..."
if ! command -v python3 &>/dev/null; then
    echo "ERROR: python3 no encontrado. Instalalo primero."
    exit 1
fi
PYTHON_VERSION=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
echo "       Python ${PYTHON_VERSION} detectado."

# ---- 2. Crear venv ----
echo "[2/5] Creando entorno virtual..."
VENV_DIR="${SCRIPT_DIR}/.venv"
if [ ! -d "${VENV_DIR}" ]; then
    python3 -m venv "${VENV_DIR}"
    echo "       Entorno virtual creado en .venv/"
else
    echo "       Entorno virtual ya existe."
fi

# ---- 3. Instalar dependencias ----
echo "[3/6] Instalando dependencias..."
source "${VENV_DIR}/bin/activate"
pip install --quiet -r "${SCRIPT_DIR}/requirements.txt"
echo "       fastembed + sqlite-vec instalados."

# ---- 4. Pre-descargar modelo de embeddings ----
echo "[4/6] Pre-descargando modelo de embeddings..."
source "${VENV_DIR}/bin/activate"
python3 -c "
from fastembed import TextEmbedding
print('       Descargando paraphrase-multilingual-MiniLM-L12-v2...')
TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')
" 2>&1 | grep -v 'UserWarning\|Downloading\|Fetching\|Download complete\|Reconstruction' || true
echo "       Modelo multilingual-MiniLM-L12-v2 (384d, ~50 lenguajes) descargado."

# ---- 5. Verificar mind.py ----
echo "[5/6] Verificando mind.py v${MIND_VERSION}..."
MIND_PATH="${SCRIPT_DIR}/lib/mind/mind.py"

if [ -f "${MIND_PATH}" ]; then
    ACTUAL_SHA=$(python3 -c "import hashlib; print(hashlib.sha256(open('${MIND_PATH}','rb').read()).hexdigest())")
    if [ "${ACTUAL_SHA}" = "${MIND_SHA256}" ]; then
        echo "       mind.py v${MIND_VERSION} verificado (SHA256 coincide)."
    else
        echo "       SHA256 no coincide. Re-descargando..."
        curl -fsSL "${MIND_URL}" -o "${MIND_PATH}"
        echo "       mind.py descargado."
    fi
else
    echo "       mind.py no encontrado. Descargando..."
    mkdir -p "$(dirname "${MIND_PATH}")"
    curl -fsSL "${MIND_URL}" -o "${MIND_PATH}"
    echo "       mind.py descargado."
fi

# ---- 6. Enlazar extension ----
echo "[6/6] Enlazando extension en DeepSeek CLI..."
mkdir -p "${DEEPSEEK_EXTENSIONS_DIR}"
LINK_PATH="${DEEPSEEK_EXTENSIONS_DIR}/${EXTENSION_NAME}"

if [ -L "${LINK_PATH}" ] || [ -d "${LINK_PATH}" ]; then
    rm -rf "${LINK_PATH}"
fi
ln -s "${SCRIPT_DIR}" "${LINK_PATH}"
echo "       Extension enlazada: ${LINK_PATH} -> ${SCRIPT_DIR}"

# ---- Crear data/ si no existe ----
mkdir -p "${SCRIPT_DIR}/data"

echo ""
echo "=============================================="
echo " Instalacion completa."
echo ""
echo " Estructura:"
echo "   Extension: ${LINK_PATH}"
echo "   Venv:      ${VENV_DIR}"
echo "   mind.py:   ${MIND_PATH}"
echo "   Data:      ${SCRIPT_DIR}/data/"
echo ""
echo " La memoria se activara en la proxima sesion"
echo " de DeepSeek CLI automaticamente."
echo "=============================================="
