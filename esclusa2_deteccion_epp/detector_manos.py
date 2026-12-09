"""Localiza manos reales con MediaPipe Hand Landmarker, para que
validador_epp.py pueda anclar cada caja de "guantes" que detecta YOLOv11 a
una mano real, en vez de solo contar cajas sin importar dónde están (evita
que una caja fantasma, p. ej. sobre la manga/bata, cuente como un guante).

Usa la API "Tasks" de MediaPipe (`mediapipe.tasks.vision.HandLandmarker`,
BaseOptions + Delegate.CPU, RunningMode.IMAGE) — mismo patrón que
liveness_engine.py de Objetivo_1 para landmarks de rostro. La API "Solutions"
clásica (`mp.solutions.hands`) no existe en mediapipe==1.0.x.

Dependencia: pip install mediapipe. Modelo de landmarks de mano (no incluido
en el paquete):
    https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
guardado como models/hand_landmarker.task (junto a best.pt).

Limitación: el modelo está entrenado sobre manos desnudas; no garantiza
detectar bien una mano con guante de nitrilo puesto. Por eso este módulo se
activa solo si config.USAR_ANCLAJE_MANOS es True (default False) — ver
validador_epp.py / interfaz_epp.py.

Uso:
    from detector_manos import DetectorManos
    detector_manos = DetectorManos(ruta_modelo=config.RUTA_MODELO_MANOS)
    cajas = detector_manos.detectar_cajas(frame_bgr)  # [(x1,y1,x2,y2), ...], 0 a 2 cajas
    ...
    detector_manos.cerrar()  # liberar el modelo al cerrar la app
"""

import os

import cv2
import mediapipe as mp

# ---------- constantes de la API Tasks de MediaPipe ----------
_BaseOptions = mp.tasks.BaseOptions
_HandLandmarker = mp.tasks.vision.HandLandmarker
_HandLandmarkerOptions = mp.tasks.vision.HandLandmarkerOptions
_RunningMode = mp.tasks.vision.RunningMode


class ModeloManosNoEncontrado(FileNotFoundError):
    pass


# ---------- detector de manos (MediaPipe Hand Landmarker) ----------
class DetectorManos:
    # ---- inicialización ----
    def __init__(self, ruta_modelo, max_manos=2, min_confianza_deteccion=0.5,
                 min_confianza_presencia=0.5, min_confianza_seguimiento=0.5,
                 margen_frac=0.35):
        """margen_frac: cuánto se agranda la caja de cada mano (fracción de
        ancho/alto) más allá de los landmarks, para cubrir el guante
        completo (puño y punta de dedos)."""
        if not os.path.exists(ruta_modelo):
            raise ModeloManosNoEncontrado(
                f"No se encontró el modelo de landmarks de mano en:\n  {ruta_modelo}\n"
                "Descárgalo de:\n"
                "  https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
                "hand_landmarker/float16/latest/hand_landmarker.task\n"
                "y colócalo en la carpeta models/ (junto a best.pt)."
            )

        opciones = _HandLandmarkerOptions(
            base_options=_BaseOptions(
                model_asset_path=ruta_modelo,
                delegate=_BaseOptions.Delegate.CPU,
            ),
            running_mode=_RunningMode.IMAGE,
            num_hands=max_manos,
            min_hand_detection_confidence=min_confianza_deteccion,
            min_hand_presence_confidence=min_confianza_presencia,
            min_tracking_confidence=min_confianza_seguimiento,
        )
        self._landmarker = _HandLandmarker.create_from_options(opciones)
        self.margen_frac = margen_frac

    # ---- detección ----
    def detectar_cajas(self, frame_bgr):
        """Devuelve una lista de 0 a max_manos cajas (x1, y1, x2, y2) en
        píxeles del propio frame, una por mano detectada, ya agrandadas con
        el margen de self.margen_frac."""
        alto, ancho = frame_bgr.shape[:2]
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
        resultado = self._landmarker.detect(mp_image)

        cajas = []
        if not resultado.hand_landmarks:
            return cajas

        for landmarks in resultado.hand_landmarks:
            xs = [p.x * ancho for p in landmarks]
            ys = [p.y * alto for p in landmarks]
            x1, x2 = min(xs), max(xs)
            y1, y2 = min(ys), max(ys)
            margen_x = (x2 - x1) * self.margen_frac
            margen_y = (y2 - y1) * self.margen_frac
            cajas.append((
                max(0.0, x1 - margen_x),
                max(0.0, y1 - margen_y),
                min(float(ancho), x2 + margen_x),
                min(float(alto), y2 + margen_y),
            ))
        return cajas

    # ---- cierre ----
    def cerrar(self):
        """Libera el modelo."""
        self._landmarker.close()
