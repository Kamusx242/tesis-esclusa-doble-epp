"""Detección (MediaPipe) + reconocimiento (face_recognition/dlib) de rostros.

Detección: MediaPipe Tasks API, modelo BlazeFace full-range.
Reconocimiento: face_recognition (dlib), embeddings de 128-d, comparados por
distancia euclidiana (menor = más parecido), umbral en config.py.

Instalación: `pip install face_recognition` (incluye los pesos del modelo,
~100 MB). Requiere Visual Studio Build Tools + CMake para compilar `dlib`.
Ver INSTRUCCIONES_ENTORNO.md.
"""

import os

import cv2
import face_recognition
import mediapipe as mp
import numpy as np

import config as _config

# ---------- constantes ----------
_BaseOptions = mp.tasks.BaseOptions
_FaceDetector = mp.tasks.vision.FaceDetector
_FaceDetectorOptions = mp.tasks.vision.FaceDetectorOptions
_RunningMode = mp.tasks.vision.RunningMode

# Margen (proporción del bounding box) usado para expandir la caja de
# MediaPipe antes de pasarla a face_recognition. Ajustable desde config.py.
MARGEN_RECORTE = getattr(_config, "MARGEN_RECORTE", 0.0)

# Número de muestras (jitters) para calcular el embedding. Más = más preciso y lento.
NUM_JITTERS_RECONOCIMIENTO = 1
NUM_JITTERS_ENROLAMIENTO = 5


class ModeloNoEncontrado(FileNotFoundError):
    pass


# ---------- resultado de detección ----------
class DeteccionRostro:
    """Resultado de detectar_rostro_principal(): bounding box + confianza +
    keypoints en coordenadas de píxel (lista de hasta 6 tuplas (x, y))."""

    def __init__(self, x, y, w, h, confianza, keypoints_px):
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.confianza = confianza
        self.keypoints_px = keypoints_px

    def __iter__(self):
        # compatibilidad retro: permite seguir haciendo x, y, w, h, conf = deteccion
        return iter((self.x, self.y, self.w, self.h, self.confianza))

    def como_ubicacion_dlib(self, frame_shape, margen=0.0):
        """Convierte (x, y, w, h) al formato que espera face_recognition:
        una tupla (top, right, bottom, left) en píxeles, con un margen
        proporcional opcional y recortada a los límites del frame."""
        alto_frame, ancho_frame = frame_shape[:2]
        margen_x = int(self.w * margen)
        margen_y = int(self.h * margen)

        left = max(0, self.x - margen_x)
        top = max(0, self.y - margen_y)
        right = min(ancho_frame, self.x + self.w + margen_x)
        bottom = min(alto_frame, self.y + self.h + margen_y)
        return (top, right, bottom, left)


# ---------- detector MediaPipe + reconocedor face_recognition ----------
class MotorFacial:
    """Detector MediaPipe + reconocedor face_recognition."""

    # ---- inicialización ----
    def __init__(self, ruta_modelo_deteccion, confianza_min=0.5):
        # usa blaze_face_full_range (config.RUTA_MODELO_DETECCION)
        if not os.path.exists(ruta_modelo_deteccion):
            raise ModeloNoEncontrado(
                f"Falta el modelo de detección en {ruta_modelo_deteccion}.\n"
                "Descárgalo de https://storage.googleapis.com/mediapipe-models/"
                "face_detector/blaze_face_full_range/float16/latest/blaze_face_full_range.tflite "
                "y colócalo en models/."
            )
        # face_recognition/dlib no necesita ruta de modelo propia (pesos incluidos en el paquete).

        opciones = _FaceDetectorOptions(
            base_options=_BaseOptions(
                model_asset_path=ruta_modelo_deteccion,
                # El delegado GPU de MediaPipe solo está soportado en Linux/Ubuntu;
                # en Windows debe ser CPU.
                delegate=_BaseOptions.Delegate.CPU,
            ),
            running_mode=_RunningMode.IMAGE,
            min_detection_confidence=confianza_min,
        )
        self._detector = _FaceDetector.create_from_options(opciones)

    # ---- detección ----
    def detectar_rostro_principal(self, frame_bgr):
        """Devuelve un DeteccionRostro del rostro con mayor confianza, o None."""
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
        resultado = self._detector.detect(mp_image)

        if not resultado.detections:
            return None

        mejor = max(resultado.detections, key=lambda d: d.categories[0].score)
        bbox = mejor.bounding_box
        alto_frame, ancho_frame = frame_bgr.shape[:2]

        keypoints_px = []
        if mejor.keypoints:
            for kp in mejor.keypoints:
                # MediaPipe entrega los keypoints normalizados [0,1]
                keypoints_px.append((kp.x * ancho_frame, kp.y * alto_frame))

        return DeteccionRostro(
            x=bbox.origin_x, y=bbox.origin_y, w=bbox.width, h=bbox.height,
            confianza=mejor.categories[0].score, keypoints_px=keypoints_px,
        )

    # ---- reconocimiento (embedding + comparación) ----
    def extraer_embedding(self, frame_bgr, deteccion, num_jitters=None):
        """Calcula el embedding de 128-d (face_recognition/dlib). None si no se pudo."""
        if num_jitters is None:
            num_jitters = NUM_JITTERS_RECONOCIMIENTO

        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        ubicacion = deteccion.como_ubicacion_dlib(frame_bgr.shape, margen=MARGEN_RECORTE)

        embeddings = face_recognition.face_encodings(
            frame_rgb, known_face_locations=[ubicacion], num_jitters=num_jitters
        )
        if not embeddings:
            return None
        return embeddings[0].tolist()

    def comparar(self, embedding1, embedding2):
        """Distancia euclidiana entre dos embeddings (menor = más parecido)."""
        e1 = np.array(embedding1, dtype=np.float64)
        e2 = np.array(embedding2, dtype=np.float64)
        return float(face_recognition.face_distance([e1], e2)[0])

    def menor_distancia_contra_participante(self, embedding, embeddings_participante):
        """Distancia mínima contra los embeddings guardados de un participante."""
        if not embeddings_participante:
            return float("inf")
        return min(self.comparar(embedding, e) for e in embeddings_participante)

    def identificar(self, embedding, participantes, umbral):
        """Compara contra los participantes enrolados. Devuelve (id, nombre, distancia_minima); id=None si no coincide."""
        mejor_id, mejor_nombre, mejor_distancia = None, None, float("inf")
        for p in participantes:
            distancia = self.menor_distancia_contra_participante(embedding, p["embeddings"])
            if distancia < mejor_distancia:
                mejor_id, mejor_nombre, mejor_distancia = p["id"], p["nombre"], distancia

        if mejor_distancia <= umbral:
            return mejor_id, mejor_nombre, mejor_distancia
        return None, None, mejor_distancia

    def cerrar(self):
        """Libera el detector."""
        self._detector.close()
