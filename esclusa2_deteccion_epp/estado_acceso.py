"""Puente con el estado de Objetivo_1 (autorización de esclusa 1) + estado
propio de aforo de la zona de aislamiento (Baño).

Dos archivos JSON en la misma carpeta, cada uno con un solo dueño:
  - estado_acceso.json      -> de Objetivo_1. Aquí solo se lee, y se llama a
                               reiniciar_autorizacion_esclusa1() (reimplementada
                               con el mismo esquema; son dos proyectos/venvs
                               distintos que comparten el archivo).
  - aforo_aislamiento.json  -> de este proyecto. Objetivo_1 solo lee.

esclusa1_autorizado: token de un solo uso, se consume de inmediato.
habitacion_ocupada: True mientras la persona esté físicamente en la
Habitación (incluye reintentos). TIMEOUT_HABITACION_OCUPADA_S y
TIMEOUT_AUTORIZACION_ESCLUSA1_S son seguros de tiempo para cada uno.

resetear_todo_el_estado() limpia ambos archivos (botón manual en la
interfaz; usar solo con certeza de que no hay nadie físicamente en ninguna
zona).

obtener_advertencia_ambiguedad(): diagnóstico puro, no cambia ninguna
decisión. Si el Caso 2 (token de ingreso pendiente) se dispara mientras
también hay gente contando en el aislamiento (Caso 3 también aplicaba),
deja una nota en observaciones del CSV — sin sensor físico de puerta, el
sistema no puede confirmar cuál de los dos era la presencia real, así que
siempre prioriza ingreso.
"""

import json
import os
import tempfile
import time
from datetime import datetime

import config


# ---------- archivo de Objetivo_1 (estado_acceso.json) — solo lectura + reiniciar() ----------

def _estado_vacio_esclusa1() -> dict:
    return {
        "esclusa1_autorizado": False,
        "participante_id": None,
        "timestamp_autorizacion": None,
        "puerta1_confirmada_cerrada": False,
    }


def leer_estado_esclusa1() -> dict:
    ruta = config.RUTA_ESTADO_ACCESO
    if not os.path.exists(ruta):
        return _estado_vacio_esclusa1()
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return _estado_vacio_esclusa1()


def reiniciar_autorizacion_esclusa1() -> None:
    """Equivalente a reiniciar() de Objetivo_1 -- reimplementada aquí (no
    importada: son dos proyectos/venvs distintos) con el mismo esquema."""
    ruta = config.RUTA_ESTADO_ACCESO
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    ruta_tmp = ruta + ".tmp"
    with open(ruta_tmp, "w", encoding="utf-8") as f:
        json.dump(_estado_vacio_esclusa1(), f, ensure_ascii=False, indent=2)
    os.replace(ruta_tmp, ruta)


def _autorizacion_esclusa1_vencida(estado1: dict) -> bool:
    ts = estado1.get("timestamp_autorizacion")
    if not ts:
        return False
    try:
        momento = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return False
    return (datetime.now() - momento).total_seconds() > config.TIMEOUT_AUTORIZACION_ESCLUSA1_S


# ---------- archivo propio (aforo_aislamiento.json) ----------

def _estado_default_aforo() -> dict:
    return {
        "habitacion_ocupada": False,
        "motivo_ocupacion": None,
        "ocupado_desde_epoch": None,
        "contador_en_aislamiento": 0,
        "aforo_maximo_aislamiento": config.AFORO_MAXIMO_AISLAMIENTO,
        "ultima_actualizacion": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def leer_estado_aforo() -> dict:
    ruta = config.RUTA_ESTADO_AFORO
    if not os.path.exists(ruta):
        estado = _estado_default_aforo()
        _escribir_estado_aforo(estado)
        return estado
    with open(ruta, "r", encoding="utf-8") as f:
        estado = json.load(f)
    estado.setdefault("ocupado_desde_epoch", None)
    return estado


def _escribir_estado_aforo(estado: dict) -> None:
    ruta = config.RUTA_ESTADO_AFORO
    carpeta = os.path.dirname(ruta) or "."
    os.makedirs(carpeta, exist_ok=True)
    fd, ruta_temporal = tempfile.mkstemp(dir=carpeta, prefix=".aforo_aislamiento_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(estado, f, indent=2, ensure_ascii=False)
        os.replace(ruta_temporal, ruta)
    except Exception:
        if os.path.exists(ruta_temporal):
            os.remove(ruta_temporal)
        raise


def _ocupacion_vencida(aforo: dict) -> bool:
    inicio = aforo.get("ocupado_desde_epoch")
    if not inicio:
        return False
    return (time.time() - inicio) > config.TIMEOUT_HABITACION_OCUPADA_S


def _marcar_ocupada(aforo: dict, motivo: str) -> None:
    aforo["habitacion_ocupada"] = True
    aforo["motivo_ocupacion"] = motivo
    aforo["ocupado_desde_epoch"] = time.time()
    aforo["ultima_actualizacion"] = time.strftime("%Y-%m-%d %H:%M:%S")


def _liberar_habitacion(aforo: dict) -> None:
    aforo["habitacion_ocupada"] = False
    aforo["motivo_ocupacion"] = None
    aforo["ocupado_desde_epoch"] = None
    aforo["ultima_actualizacion"] = time.strftime("%Y-%m-%d %H:%M:%S")


def marcar_ocupacion_en_curso(motivo: str) -> None:
    """Marca la Habitación como ocupada (motivo "colocacion" o "retiro") sin
    decidir nada más. Si ya estaba ocupada (p.ej. reintento sobre el mismo
    bloque), no hace nada."""
    aforo = leer_estado_aforo()
    if not aforo["habitacion_ocupada"]:
        _marcar_ocupada(aforo, motivo)
        _escribir_estado_aforo(aforo)


def resetear_todo_el_estado() -> None:
    """Reseteo manual completo (botón en la interfaz). Limpia ambos
    archivos."""
    reiniciar_autorizacion_esclusa1()
    _escribir_estado_aforo(_estado_default_aforo())


# ---------- lógica de esclusa 2 ----------

_ultima_advertencia_ambiguedad = None


def obtener_advertencia_ambiguedad():
    """Diagnóstico puro, no cambia ninguna decisión: si la última llamada a
    detectar_presencia_en_habitacion() encontró un token de ingreso
    pendiente Y, al mismo tiempo, gente contando en el aislamiento (ambos
    casos aplicaban, se priorizó el ingreso), devuelve una nota para las
    observaciones del CSV. None si no hubo ambigüedad."""
    return _ultima_advertencia_ambiguedad


# ---- control secuencial (ingreso) ----
def detectar_presencia_en_habitacion(ignorar_control_secuencial: bool = None) -> str:
    """Esclusa 2 llama a esto en cuanto detecta a alguien en el encuadre,
    ANTES de correr el modelo de EPP. Devuelve "colocacion", "retiro" o
    "control_no_autorizado"."""
    global _ultima_advertencia_ambiguedad
    _ultima_advertencia_ambiguedad = None

    if ignorar_control_secuencial is None:
        ignorar_control_secuencial = config.IGNORAR_CONTROL_SECUENCIAL_POR_DEFECTO

    aforo = leer_estado_aforo()

    if aforo["habitacion_ocupada"] and _ocupacion_vencida(aforo):
        _liberar_habitacion(aforo)
        _escribir_estado_aforo(aforo)

    # Caso 1 (unificado): reintento de algo ya reclamado -- no se vuelve a
    # tocar el contador ni el token de esclusa 1.
    if aforo["habitacion_ocupada"]:
        return aforo["motivo_ocupacion"]

    # Caso 2: ¿autorización nueva de esclusa 1 sin reclamar?
    estado1 = leer_estado_esclusa1()
    if estado1["esclusa1_autorizado"]:
        if _autorizacion_esclusa1_vencida(estado1):
            reiniciar_autorizacion_esclusa1()
        else:
            if aforo["contador_en_aislamiento"] > 0:
                _ultima_advertencia_ambiguedad = (
                    "ambigüedad: había un token de ingreso pendiente Y "
                    f"{aforo['contador_en_aislamiento']} persona(s) contando en el aislamiento "
                    "al mismo tiempo -- se priorizó ingreso (Caso 2 sobre Caso 3), sin "
                    "forma de confirmar cuál de los dos era la presencia real."
                )
            reiniciar_autorizacion_esclusa1()
            _marcar_ocupada(aforo, "colocacion")
            _escribir_estado_aforo(aforo)
            return "colocacion"

    # Caso 3: ¿alguien en el Baño que podría estar regresando?
    if aforo["contador_en_aislamiento"] > 0:
        aforo["contador_en_aislamiento"] -= 1
        _marcar_ocupada(aforo, "retiro")
        _escribir_estado_aforo(aforo)
        return "retiro"

    # Caso 4: sin explicación legítima.
    if ignorar_control_secuencial:
        return "colocacion"
    return "control_no_autorizado"


# ---- aforo del Baño (ingreso / egreso) ----
def intentar_abrir_ingreso() -> tuple:
    """Esclusa 2 llama a esto DESPUÉS de que validador_epp.py decidió
    cumple_protocolo=True para direccion="ingreso"."""
    aforo = leer_estado_aforo()
    if aforo["contador_en_aislamiento"] >= aforo["aforo_maximo_aislamiento"]:
        return False, "aforo_lleno"
    aforo["contador_en_aislamiento"] += 1
    _liberar_habitacion(aforo)
    _escribir_estado_aforo(aforo)
    return True, ""


def finalizar_retiro_y_egreso() -> None:
    """Esclusa 2 llama a esto después de confirmar cumple_protocolo=True
    para direccion="egreso", antes de pedirle al ESP32 de esclusa 1 que
    reabra."""
    aforo = leer_estado_aforo()
    _liberar_habitacion(aforo)
    _escribir_estado_aforo(aforo)
