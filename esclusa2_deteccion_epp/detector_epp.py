"""Envoltorio de ultralytics.YOLO para detectar EPP (mascarilla/bata/guantes)
en un fotograma de la cámara (array OpenCV BGR).

Carga el modelo entrenado (config.RUTA_MODELO_EPP) una sola vez; detectar(frame)
corre inferencia sobre un fotograma individual.
"""

import config
from ultralytics import YOLO


# ---------- detector EPP (YOLOv11) ----------
class DetectorEPP:
    # ---- inicialización ----
    def __init__(self, ruta_modelo=None, confianza_min=None):
        self.ruta_modelo = ruta_modelo or config.RUTA_MODELO_EPP
        self.confianza_min = (
            confianza_min if confianza_min is not None else config.YOLO_CONFIANZA_MIN
        )
        self.modelo = YOLO(self.ruta_modelo)

    # ---- inferencia ----
    def detectar(self, frame):
        """Devuelve una lista de dicts, uno por caja detectada:
        {"clase": str, "confianza": float, "caja_xyxy": (x1, y1, x2, y2)}
        Vacía si no se detectó nada por encima de self.confianza_min."""
        resultados = self.modelo.predict(frame, conf=self.confianza_min, verbose=False)
        detecciones = []
        for r in resultados:
            if r.boxes is None or len(r.boxes) == 0:
                continue
            clases_id = r.boxes.cls.int().tolist()
            confianzas = r.boxes.conf.tolist()
            cajas = r.boxes.xyxy.tolist()
            for clase_id, confianza, caja in zip(clases_id, confianzas, cajas):
                nombre_clase = r.names.get(clase_id, f"clase_{clase_id}")
                detecciones.append({
                    "clase": nombre_clase,
                    "confianza": confianza,
                    "caja_xyxy": tuple(caja),
                })
        return detecciones

    def clases_detectadas(self, frame):
        """Conjunto de nombres de clase detectados en el fotograma (sin
        duplicar ni dar la caja) — lo que necesita validador_epp.py para
        decidir si el EPP está completo o no."""
        return {d["clase"] for d in self.detectar(frame)}
