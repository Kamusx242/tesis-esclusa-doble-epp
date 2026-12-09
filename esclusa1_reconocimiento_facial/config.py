"""Configuración centralizada del módulo de Esclusa 1 (reconocimiento facial)."""

import os

CARPETA_BASE = os.path.dirname(os.path.abspath(__file__))
CARPETA_MODELOS = os.path.join(CARPETA_BASE, "models")
CARPETA_DATA = os.path.join(CARPETA_BASE, "data")
CARPETA_LOGS = os.path.join(CARPETA_BASE, "logs")
CARPETA_CAPTURAS = os.path.join(CARPETA_BASE, "capturas")

# --- Modelos ---
# Detección: MediaPipe BlazeFace, variante full-range (modelo en models/).
# La variante short-range no se usa en este proyecto.
RUTA_MODELO_DETECCION = os.path.join(CARPETA_MODELOS, "blaze_face_full_range.tflite")
# Reconocimiento: face_recognition/dlib (pesos incluidos en el paquete).

# --- Base de datos de rostros autorizados ---
RUTA_DB_ROSTROS = os.path.join(CARPETA_DATA, "rostros_autorizados.json")

# --- Cámara ---
INDICE_CAMARA = 0  # cámara integrada de la laptop.

# --- Condiciones controladas ---
# Iluminación medida con luxómetro, por bloque de repeticiones.
LUX_UMBRAL_BUENA_MIN = 300   # ≥ esto = "Buena"
LUX_UMBRAL_BAJA_MAX = 50     # ≤ esto = "Baja"

# Distancia marcada con cinta métrica desde la cámara.
DISTANCIA_DENTRO_RANGO_M = 2.0
DISTANCIA_FUERA_RANGO_M = 3.5

# --- Reconocimiento ---
CONFIANZA_MIN_DETECCION = 0.5  # umbral de MediaPipe para considerar que SÍ hay un rostro

# Distancia euclidiana máxima entre embeddings (face_recognition) para
# aceptar el acceso: se acepta cuando distancia <= umbral. Valor de
# referencia de la librería.
UMBRAL_DISTANCIA_FACIAL = 0.6

# Margen para expandir el bounding box de MediaPipe antes de pasarlo a
# face_recognition (0.0 = sin margen).
MARGEN_RECORTE = 0.0

# Rango de fotos para realizar el enrolamiento
MIN_FOTOS_ENROLAMIENTO = 5
MAX_FOTOS_ENROLAMIENTO = 10

# --- Logging de eventos (Fase 3, Dimensión 1) ---
RUTA_CSV_EVENTOS = os.path.join(CARPETA_LOGS, "ficha_registro_esclusa1.csv")

# --- Estado compartido con Esclusa 2 (se usará en el Objetivo 2) ---
_RAIZ_REPO = os.path.dirname(CARPETA_BASE)
# Carpeta compartida con esclusa 2 (proyecto/venv distinto). Los dos .json de
# esa carpeta se crean solos en tiempo de ejecucion; no se versionan en git.
RUTA_ESTADO_ACCESO = os.path.join(_RAIZ_REPO, "estado_compartido", "estado_acceso.json")

# --- ESP32 / puerta (esclusa 1) ---
ESP32_BASE_URL = "http://192.168.0.135"  # IP reservada por DHCP/MAC en el router
ESP32_TIMEOUT_S = 4.0          # timeout corto: si no hay hardware, que falle rápido y siga en modo simulado

SERVO_ANGULO_CERRADO = 0
SERVO_ANGULO_ABIERTO = 90
ESP32_DURACION_APERTURA_MS = 3000  # tiempo que se mantiene el servo en ángulo "abierto" antes de volver a "cerrado"
TIMEOUT_ESPERA_CIERRE_S = 8.0  # tiempo máx. esperando la confirmación de "puerta cerrada" del ESP32 antes de continuar igual

# --- Registro de intentos ---
CONFIANZA_MIN_REGISTRO = 0.5  # confianza mínima de MediaPipe para registrar un intento

# --- Liveness (parpadeo) — módulo exploratorio, desactivado por defecto ---
RUTA_MODELO_LANDMARKER = os.path.join(CARPETA_MODELOS, "face_landmarker.task")
LIVENESS_HABILITADO = False
LIVENESS_BLOQUEA_ACCESO = False

LIVENESS_EAR_UMBRAL_PARPADEO = 0.21          # EAR por debajo = "ojo cerrado" (Soukupová & Čech, 2016)
LIVENESS_EAR_FRAMES_CONSECUTIVOS_MIN = 2     # frames seguidos para contar parpadeo
LIVENESS_FRAMES_VENTANA = 45                 # ventana evaluada (~1.5s)
LIVENESS_MIN_FRAMES_VALIDOS = 10             # mínimo de frames válidos para dar veredicto

# --- Control secuencial (esclusa 2) ---
VERIFICAR_AUTORIZACION_PENDIENTE = False # bloquea esclusa 1 si hay autorización pendiente sin reclamar

