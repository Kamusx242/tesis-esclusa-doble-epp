"""Prueba de vida (liveness) por detección de parpadeo — módulo exploratorio,
fuera del alcance del plan de tesis aprobado. Desactivado por defecto
(config.LIVENESS_HABILITADO=False); no participa en la decisión de identidad
(face_engine.py).

Técnica: Eye Aspect Ratio (EAR) sobre varios frames, vía MediaPipe Face
Landmarker (478 landmarks, modelo face_landmarker.task).

Fórmula EAR (Soukupová & Čech, 2016):
    EAR = (||p2-p6|| + ||p3-p5||) / (2 * ||p1-p4||)
p1..p6: 6 puntos alrededor del ojo (p1,p4 = comisuras; p2,p3,p5,p6 = párpado).

Limitación: distingue foto/pantalla estática de persona real; no detecta un
ataque con video.
"""

import math
import os

import mediapipe as mp
import cv2

_BaseOptions = mp.tasks.BaseOptions
_FaceLandmarker = mp.tasks.vision.FaceLandmarker
_FaceLandmarkerOptions = mp.tasks.vision.FaceLandmarkerOptions
_RunningMode = mp.tasks.vision.RunningMode

# ---------- constantes e índices de landmarks ----------
# (p1, p2, p3, p4, p5, p6) por ojo — ver docstring del módulo.
IDX_OJO_DERECHO = (33, 160, 158, 133, 153, 144)
IDX_OJO_IZQUIERDO = (362, 385, 387, 263, 373, 380)


class ModeloLivenessNoEncontrado(FileNotFoundError):
    pass


# ---------- cálculo de EAR ----------
def _distancia(p1, p2):
    """Distancia entre 2 puntos."""
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def _ear_de_ojo(puntos, indices):
    """EAR (Eye Aspect Ratio) de un ojo."""
    p1, p2, p3, p4, p5, p6 = (puntos[i] for i in indices)
    horizontal = _distancia(p1, p4)
    if horizontal == 0:
        return None
    vertical = _distancia(p2, p6) + _distancia(p3, p5)
    return vertical / (2.0 * horizontal)


# ---------- detector de parpadeo ----------
class MotorLiveness:
    """Detector de parpadeo (liveness exploratorio)."""

    def __init__(self, ruta_modelo_landmarker, min_confianza_deteccion=0.5):
        if not os.path.exists(ruta_modelo_landmarker):
            raise ModeloLivenessNoEncontrado(
                f"Falta el modelo de landmarks en {ruta_modelo_landmarker}.\n"
                "Descárgalo de https://storage.googleapis.com/mediapipe-models/"
                "face_landmarker/face_landmarker/float16/latest/face_landmarker.task "
                "y colócalo en models/."
            )

        opciones = _FaceLandmarkerOptions(
            base_options=_BaseOptions(
                model_asset_path=ruta_modelo_landmarker,
                delegate=_BaseOptions.Delegate.CPU,
            ),
            running_mode=_RunningMode.IMAGE,
            num_faces=1,
            min_face_detection_confidence=min_confianza_deteccion,
        )
        self._landmarker = _FaceLandmarker.create_from_options(opciones)

    def calcular_ear_frame(self, frame_bgr):
        """EAR promedio de ambos ojos para un frame, o None si no hay landmarks."""
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
        resultado = self._landmarker.detect(mp_image)

        if not resultado.face_landmarks:
            return None

        landmarks = resultado.face_landmarks[0]
        alto, ancho = frame_bgr.shape[:2]
        puntos = [(lm.x * ancho, lm.y * alto) for lm in landmarks]

        ear_d = _ear_de_ojo(puntos, IDX_OJO_DERECHO)
        ear_i = _ear_de_ojo(puntos, IDX_OJO_IZQUIERDO)
        if ear_d is None or ear_i is None:
            return None
        return (ear_d + ear_i) / 2.0

    def detectar_parpadeo_en_buffer(
        self, frames_bgr, umbral, frames_consecutivos_min, min_frames_validos
    ):
        """Busca un parpadeo en una lista de frames. Devuelve (resultado, ears):
        True=parpadeo detectado, False=sin parpadeo, None=no evaluado."""
        ears = [self.calcular_ear_frame(f) for f in frames_bgr]
        ears_validos = [e for e in ears if e is not None]

        if len(ears_validos) < min_frames_validos:
            return None, ears

        consecutivos = 0
        parpadeo_detectado = False
        for e in ears:
            if e is not None and e < umbral:
                consecutivos += 1
                if consecutivos >= frames_consecutivos_min:
                    parpadeo_detectado = True
                    break
            else:
                consecutivos = 0

        return parpadeo_detectado, ears

    def cerrar(self):
        """Libera el landmarker."""
        self._landmarker.close()
