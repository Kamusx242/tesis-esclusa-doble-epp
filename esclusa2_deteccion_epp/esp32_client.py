"""Cliente HTTP para un ESP32 de esclusa (motor/luces/alarma).

Endpoints:
    POST /abrir    body {"duracion_ms": int} — bloqueante: el firmware
                    responde solo después de abrir, esperar duracion_ms y
                    cerrar. El cliente exige timeout_s por encima de
                    duracion_ms/1000 + margen, y lo valida al construirse.
    POST /denegar  sin body — enciende LED rojo + alarma (no bloqueante)
    GET  /estado   sin body — estado actual del ESP32

Modo simulado: si el ESP32 no responde, el cliente no lanza la excepción —
registra la razón y actúa como si la acción hubiera ocurrido, para que las
pruebas de software (que miden la decisión del sistema, no el motor físico)
no se bloqueen por un problema de hardware.

Uso:
    from esp32_client import ESP32Client

    cliente = ESP32Client(
        base_url=config.ESP32_BASE_URL_ESCLUSA2,
        timeout_s=config.ESP32_TIMEOUT_S,
        duracion_apertura_ms=config.ESP32_DURACION_APERTURA_MS,
    )
    resultado = cliente.abrir()
    # resultado.ok -> True/False (True incluye modo simulado)
    # resultado.simulado -> True si no se pudo contactar al ESP32 real
    # resultado.observacion -> texto para la columna "observaciones" del CSV
"""

from dataclasses import dataclass
from typing import Optional

import requests


@dataclass
class ResultadoESP32:
    ok: bool
    simulado: bool
    observacion: str = ""


# ---------- cliente HTTP (abrir / denegar / consultar estado) ----------
class ESP32Client:
    # ---- inicialización ----
    def __init__(self, base_url: str, timeout_s: float, duracion_apertura_ms: int):
        margen_minimo_s = (duracion_apertura_ms / 1000.0) + 1.0
        if timeout_s < margen_minimo_s:
            raise ValueError(
                f"timeout_s={timeout_s} es menor que duracion_apertura_ms/1000 + 1s de margen "
                f"({margen_minimo_s:.1f}s). POST /abrir no responde hasta esperar "
                f"duracion_apertura_ms completos — con un timeout menor la petición expira "
                f"(\"Read timed out\") aunque el hardware esté sano. "
                f"Sube timeout_s a por lo menos {margen_minimo_s:.1f}."
            )
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.duracion_apertura_ms = duracion_apertura_ms

    def abrir(self) -> ResultadoESP32:
        try:
            r = requests.post(
                f"{self.base_url}/abrir",
                json={"duracion_ms": self.duracion_apertura_ms},
                timeout=self.timeout_s,
            )
            r.raise_for_status()
            return ResultadoESP32(ok=True, simulado=False)
        except requests.exceptions.RequestException as e:
            return ResultadoESP32(
                ok=True,  # ok a nivel de flujo de software -- solo que quedó en modo simulado
                simulado=True,
                observacion=f"ESP32 esclusa 2 no disponible, simulando apertura (motivo: {e})",
            )

    def denegar(self) -> ResultadoESP32:
        try:
            r = requests.post(f"{self.base_url}/denegar", timeout=self.timeout_s)
            r.raise_for_status()
            return ResultadoESP32(ok=True, simulado=False)
        except requests.exceptions.RequestException as e:
            return ResultadoESP32(
                ok=True,
                simulado=True,
                observacion=f"ESP32 esclusa 2 no disponible, simulando denegación (motivo: {e})",
            )

    # ---- consulta de estado ----
    def estado(self) -> Optional[dict]:
        """Devuelve el JSON de GET /estado, o None si no se pudo contactar
        (sin modo simulado — solo para diagnóstico/logging)."""
        try:
            r = requests.get(f"{self.base_url}/estado", timeout=self.timeout_s)
            r.raise_for_status()
            return r.json()
        except requests.exceptions.RequestException:
            return None
