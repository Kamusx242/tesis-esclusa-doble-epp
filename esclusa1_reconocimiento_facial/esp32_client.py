"""Cliente HTTP hacia el ESP32 de esclusa 1.

Si el ESP32 no responde (timeout o error), funciona en modo simulado sin
detener el programa. IP configurada en ESP32_BASE_URL (config.py).
"""

import dataclasses
import time

import requests

import config


@dataclasses.dataclass
class RespuestaESP32:
    """Resultado de abrir/denegar."""
    ok: bool
    simulado: bool
    detalle: str = ""


@dataclasses.dataclass
class EstadoESP32:
    """Estado de la puerta."""
    puerta_cerrada: bool
    simulado: bool
    detalle: str = ""


# ---------- cliente HTTP (abrir / denegar / consultar estado) ----------
class ClienteESP32:
    """Cliente HTTP del ESP32 (esclusa 1)."""

    def __init__(self, base_url=None, timeout_s=None):
        self.base_url = base_url or config.ESP32_BASE_URL
        self.timeout_s = timeout_s if timeout_s is not None else config.ESP32_TIMEOUT_S

    def abrir(self, duracion_ms=None):
        """Abre la puerta."""
        duracion_ms = duracion_ms or config.ESP32_DURACION_APERTURA_MS
        try:
            r = requests.post(
                f"{self.base_url}/abrir", json={"duracion_ms": duracion_ms}, timeout=self.timeout_s
            )
            r.raise_for_status()
            return RespuestaESP32(ok=True, simulado=False, detalle="Comando /abrir enviado correctamente")
        except requests.exceptions.RequestException as e:
            return RespuestaESP32(
                ok=True, simulado=True,
                detalle=f"ESP32 no disponible, simulando apertura (motivo: {e})",
            )

    def denegar(self):
        """Deniega el paso."""
        try:
            r = requests.post(f"{self.base_url}/denegar", timeout=self.timeout_s)
            r.raise_for_status()
            return RespuestaESP32(ok=True, simulado=False, detalle="Comando /denegar enviado correctamente")
        except requests.exceptions.RequestException as e:
            return RespuestaESP32(
                ok=True, simulado=True,
                detalle=f"ESP32 no disponible, simulando denegación (motivo: {e})",
            )

    def obtener_estado(self):
        """Consulta el estado de la puerta."""
        try:
            r = requests.get(f"{self.base_url}/estado", timeout=self.timeout_s)
            r.raise_for_status()
            datos = r.json()
            return EstadoESP32(
                puerta_cerrada=(datos.get("puerta") == "cerrada"),
                simulado=False,
                detalle=str(datos),
            )
        except requests.exceptions.RequestException as e:
            # Sin hardware, se asume "cerrada" para no bloquear el flujo de pruebas.
            return EstadoESP32(
                puerta_cerrada=True, simulado=True,
                detalle=f"ESP32 no disponible, se asume puerta cerrada (motivo: {e})",
            )


# ---------- espera no bloqueante del cierre de puerta ----------
class EsperaCierrePuerta:
    """Espera no bloqueante (para usar con root.after en la GUI) a que el ESP32
    confirme que la puerta volvió a cerrarse, con timeout."""

    def __init__(self, cliente: ClienteESP32, timeout_s=None):
        self.cliente = cliente
        self.timeout_s = timeout_s if timeout_s is not None else config.TIMEOUT_ESPERA_CIERRE_S
        self._inicio = None

    def iniciar(self):
        """Arranca el cronómetro."""
        self._inicio = time.monotonic()

    def verificar(self):
        """Devuelve (terminado: bool, estado: EstadoESP32 | None).
        Llamar periódicamente (p.ej. cada 500ms vía root.after) hasta que
        terminado sea True."""
        estado = self.cliente.obtener_estado()
        if estado.puerta_cerrada:
            return True, estado
        if time.monotonic() - self._inicio > self.timeout_s:
            return True, estado  # se agotó el tiempo: se continúa igual, pero queda registrado en 'detalle'
        return False, estado
