"""Configuración — Objetivo Específico 2 y 3 (Esclusa 2, detección de EPP)."""

import os

# ---------- Carpetas base ----------
CARPETA_BASE = os.path.dirname(os.path.abspath(__file__))
CARPETA_DATA = os.path.join(CARPETA_BASE, "data")
CARPETA_MODELOS = os.path.join(CARPETA_BASE, "models")
CARPETA_CAPTURAS = os.path.join(CARPETA_BASE, "capturas")

# Cajas de "guantes" exigidas en INGRESO para considerar "guantes" completo
# (ambas manos). No aplica a egreso (ahí basta 1 detectado para bloquear el paso).
NUM_GUANTES_REQUERIDOS_INGRESO = 2
TIMEOUT_HABITACION_OCUPADA_S = 180
TIMEOUT_AUTORIZACION_ESCLUSA1_S = 120

# ---------- Estado compartido entre esclusa 1 y esclusa 2 ----------
# Dos archivos, cada uno con un solo dueño (ver estado_acceso.py):
#   - RUTA_ESTADO_ACCESO: de Objetivo_1, este proyecto solo lee.
#   - RUTA_ESTADO_AFORO: de este proyecto, Objetivo_1 solo lee.
_RAIZ_REPO = os.path.dirname(CARPETA_BASE)
# Carpeta compartida con esclusa 1 (proyecto/venv distinto). Los dos .json de
# esa carpeta se crean solos en tiempo de ejecucion; no se versionan en git.
_CARPETA_ESTADO_COMPARTIDO = os.path.join(_RAIZ_REPO, "estado_compartido")
RUTA_ESTADO_ACCESO = os.path.join(_CARPETA_ESTADO_COMPARTIDO, "estado_acceso.json")
RUTA_ESTADO_AFORO = os.path.join(_CARPETA_ESTADO_COMPARTIDO, "aforo_aislamiento.json")

# ---------- Cámara IP (RTSP) ----------
# Stream principal ch00_0 (2304x1296, ~21fps, sin rotación), vía camara_rtsp.py
# (reconexión automática + TCP).
def _cargar_dotenv_simple(ruta):
    """Carga variables de un archivo .env (KEY=VALUE) sin depender de paquetes
    externos. No sobrescribe variables que ya existan en el entorno."""
    if not os.path.isfile(ruta):
        return
    with open(ruta, "r", encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            clave, _, valor = linea.partition("=")
            os.environ.setdefault(clave.strip(), valor.strip())


_cargar_dotenv_simple(os.path.join(_RAIZ_REPO, ".env"))

# Credenciales reales SOLO en tu .env local (ver .env.example) — nunca en este
# archivo. .env esta en .gitignore y no se sube a git.
RTSP_URL = os.environ.get(
    "EPP_RTSP_URL",
    "rtsp://usuario:password@IP_DE_TU_CAMARA:554/live/ch00_0",
)

# Frames de video que se saltan entre cada inferencia de YOLO (fluidez del
# video / carga de CPU-GPU; no afecta el tiempo de respuesta medido).
PROCESAR_CADA_N_FRAMES = 3

# ---------- Modelo YOLOv11 ----------
RUTA_MODELO_EPP = os.path.join(CARPETA_MODELOS, "best.pt")

# Umbral de confianza mínima (pasado a model.predict() y usado por
# validador_epp.py), mismo valor para las 3 clases.
YOLO_CONFIANZA_MIN = 0.7

# ---------- Anclaje de "guantes" a manos reales (MediaPipe Hand Landmarker) ----------
# Evita contar una caja fantasma de "guantes" (p. ej. sobre la manga/bata)
# junto a un guante real. Desactivado por defecto: el modelo de manos está
# entrenado sobre manos desnudas, no garantiza detectar bien una mano
# enguantada — ver detector_manos.py / validador_epp.py.
#
# Requiere: pip install mediapipe, y descargar el modelo:
#   https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
# guardado como models/hand_landmarker.task.
USAR_ANCLAJE_MANOS = False
RUTA_MODELO_MANOS = os.path.join(CARPETA_MODELOS, "hand_landmarker.task")

# Margen para agrandar la caja de cada mano (fracción de ancho/alto) más allá
# de los landmarks, para cubrir el guante completo. Ver detector_manos.py.
MARGEN_MANO_FRAC = 0.35

# El orden debe coincidir con el de data.yaml del dataset de entrenamiento.
MAPA_CLASES = {
    0: "mascarilla",
    1: "bata",
    2: "guantes",
}

# Las 3 clases que el protocolo exige para considerar el EPP "completo".
CLASES_EPP_REQUERIDAS = ["mascarilla", "bata", "guantes"]

# ---------- ESP32 — dos instancias ----------
# Esclusa 2 abre Habitación -> Baño en el ingreso (Objetivo 2).
ESP32_BASE_URL_ESCLUSA2 = "http://192.168.0.136"

# Esclusa 1 (la misma de la entrada) se reabre en el egreso (Objetivo 3) —
# no hay una tercera puerta. interfaz_epp.py la usa solo para el paso de salida.
ESP32_BASE_URL_ESCLUSA1 = "http://192.168.0.145"

ESP32_TIMEOUT_S = 4.0  # timeout corto rompe /abrir si el firmware tarda en responder

ESP32_DURACION_APERTURA_MS = 3000
ESP32_DURACION_BUZZER_DENEGADO_MS = 1000

# ---------- Registro de eventos (CSV) ----------
RUTA_CSV_EVENTOS_EPP = os.path.join(CARPETA_DATA, "ficha_registro_esclusa2.csv")

# ---------- Control secuencial ----------
# Activado por defecto: la interfaz tiene una casilla "Ignorar control
# secuencial" (activada por defecto), que se desactiva solo para los 10
# eventos de verificación de control secuencial. Solo afecta si esclusa 1 ya
# validó a la persona — no afecta el bloqueo de Habitación/aforo del Baño,
# que son límites físicos y siempre se respetan.
IGNORAR_CONTROL_SECUENCIAL_POR_DEFECTO = True

# ---------- Aforo de la zona de aislamiento (Baño) ----------
# No es un límite técnico: hasta 2 personas pueden ingresar juntas en la
# práctica clínica real (p. ej. doctor + enfermera). El Baño no tiene cámara.
# Este valor también se escribe en estado_acceso.py para que Objetivo_1 lo lea de ahí.
AFORO_MAXIMO_AISLAMIENTO = 2
