"""Envoltorio de cv2.VideoCapture para el stream RTSP de la cámara IP, con
reconexión automática (libera y reabre el VideoCapture) tras una racha de
lecturas fallidas. Expone un contador de reconexiones por sesión.

Uso:
    from camara_rtsp import CamaraRTSP

    camara = CamaraRTSP(config.RTSP_URL)
    while True:
        ok, frame = camara.leer()
        if not ok:
            continue  # ya está reintentando/reconectando sola, solo sigue el loop
        ...
    camara.liberar()
"""

import os
import time

import cv2

# Fuerza transporte RTSP sobre TCP (evita pérdida de paquetes de UDP sobre
# wifi débil). Debe quedar seteada antes de la primera llamada a
# cv2.VideoCapture(), por eso se hace aquí al importar el módulo.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")


# ---------- cliente RTSP con reconexión automática ----------
class CamaraRTSP:
    """Envoltorio de cv2.VideoCapture para un stream RTSP, con reconexión
    automática tras una racha de lecturas fallidas."""

    # ---- inicialización ----
    def __init__(
        self,
        url: str,
        intentos_antes_de_reconectar: int = 5,
        espera_entre_reintentos_s: float = 0.3,
        espera_tras_reconectar_s: float = 2.0,
    ):
        self._url = url
        self._intentos_antes_de_reconectar = intentos_antes_de_reconectar
        self._espera_entre_reintentos_s = espera_entre_reintentos_s
        self._espera_tras_reconectar_s = espera_tras_reconectar_s

        self.n_reconexiones = 0  # contador expuesto para logging/observaciones de tesis
        self._fallos_consecutivos = 0
        self._cap = None
        self._abrir()

    def _abrir(self):
        if self._cap is not None:
            self._cap.release()
        print(f"[camara_rtsp] Conectando a {self._url} ...")
        self._cap = cv2.VideoCapture(self._url)
        if not self._cap.isOpened():
            print("[camara_rtsp] AVISO: no se pudo abrir el stream en este intento.")

    # ---- lectura y reconexión ----
    def leer(self):
        """Si la lectura falla repetidamente, reconecta sola y devuelve
        (False, None) mientras tanto; el llamador solo hace
        `if not ok: continue`."""
        if self._cap is None or not self._cap.isOpened():
            self._reconectar()
            return False, None

        ok, frame = self._cap.read()
        if not ok or frame is None:
            self._fallos_consecutivos += 1
            if self._fallos_consecutivos >= self._intentos_antes_de_reconectar:
                self._reconectar()
            else:
                time.sleep(self._espera_entre_reintentos_s)
            return False, None

        self._fallos_consecutivos = 0
        return True, frame

    def _reconectar(self):
        self.n_reconexiones += 1
        print(f"[camara_rtsp] Reconectando (intento #{self.n_reconexiones})...")
        self._abrir()
        self._fallos_consecutivos = 0
        time.sleep(self._espera_tras_reconectar_s)

    # ---- metadata del stream ----
    def propiedades(self):
        """Devuelve (ancho, alto, fps_nominal) reportados por el stream —
        no necesariamente el FPS real logrado al leer."""
        if self._cap is None:
            return None, None, None
        ancho = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        alto = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps_nominal = self._cap.get(cv2.CAP_PROP_FPS)
        return ancho, alto, fps_nominal

    def liberar(self):
        if self._cap is not None:
            self._cap.release()
