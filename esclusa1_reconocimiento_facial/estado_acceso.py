"""Estado compartido entre esclusa 1 y esclusa 2 (estado_acceso.json).

La esclusa 2 debe leer este archivo antes de iniciar su propia validación de
EPP: solo debe continuar si `esclusa1_autorizado` es True y
`puerta1_confirmada_cerrada` es True.
"""

import json
import os
from datetime import datetime

import config


# ---------- estado de esclusa 1 (autorización pendiente para esclusa 2) ----------
def _asegurar_carpeta():
    """Crea la carpeta si no existe."""
    os.makedirs(os.path.dirname(config.RUTA_ESTADO_ACCESO), exist_ok=True)


def _estado_vacio():
    """Estado por defecto."""
    return {
        "esclusa1_autorizado": False,
        "participante_id": None,
        "timestamp_autorizacion": None,
        "puerta1_confirmada_cerrada": False,
    }


def leer_estado():
    """Lee el estado guardado."""
    _asegurar_carpeta()
    if not os.path.exists(config.RUTA_ESTADO_ACCESO):
        return _estado_vacio()
    try:
        with open(config.RUTA_ESTADO_ACCESO, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return _estado_vacio()


def _escribir_estado(estado):
    """Guarda el estado."""
    _asegurar_carpeta()
    ruta_tmp = config.RUTA_ESTADO_ACCESO + ".tmp"
    with open(ruta_tmp, "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False, indent=2)
    os.replace(ruta_tmp, config.RUTA_ESTADO_ACCESO)


def marcar_autorizado(participante_id, puerta_confirmada_cerrada):
    """Deja la autorización pendiente para esclusa 2."""
    estado = {
        "esclusa1_autorizado": True,
        "participante_id": participante_id,
        "timestamp_autorizacion": datetime.now().isoformat(timespec="seconds"),
        "puerta1_confirmada_cerrada": puerta_confirmada_cerrada,
    }
    _escribir_estado(estado)
    return estado


def reiniciar():
    """Limpia la autorización vigente (la llama esclusa 2 al usarla)."""
    _escribir_estado(_estado_vacio())


# ---------- lectura del estado de esclusa 2 (aforo_aislamiento.json, lo escribe Objetivo_2) ----------
RUTA_ESTADO_AFORO = os.path.join(os.path.dirname(config.RUTA_ESTADO_ACCESO), "aforo_aislamiento.json")

_ESTADO_AFORO_VACIO = {
    "habitacion_ocupada": False,
    "motivo_ocupacion": None,
    "contador_en_aislamiento": 0,
    "aforo_maximo_aislamiento": 2,
}


def leer_estado_aforo():
    """Lee aforo_aislamiento.json; si no existe o está dañado, asume vacío."""
    if not os.path.exists(RUTA_ESTADO_AFORO):
        return dict(_ESTADO_AFORO_VACIO)
    try:
        with open(RUTA_ESTADO_AFORO, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return dict(_ESTADO_AFORO_VACIO)


# ---------- control secuencial (combina ambos estados) ----------
def bloqueo_esclusa2(verificar_autorizacion_pendiente=None):
    """(bloqueado, motivo). True si esclusa 1 no debe autorizar un ingreso:
    Habitación ocupada, Baño en aforo máximo, o autorización previa sin
    reclamar por esclusa 2.

    verificar_autorizacion_pendiente=None usa config.VERIFICAR_AUTORIZACION_PENDIENTE;
    Producción siempre pasa True."""
    if verificar_autorizacion_pendiente is None:
        verificar_autorizacion_pendiente = getattr(config, "VERIFICAR_AUTORIZACION_PENDIENTE", False)

    if verificar_autorizacion_pendiente:
        estado_local = leer_estado()
        if estado_local.get("esclusa1_autorizado"):
            return True, "Verificando EPP's, espere (hay una autorización pendiente sin reclamar en esclusa 2)."

    aforo = leer_estado_aforo()
    if aforo.get("habitacion_ocupada"):
        if aforo.get("motivo_ocupacion") == "retiro":
            return True, "Esclusa 2 en uso: alguien está retirando su EPP en la Habitación."
        return True, "Esclusa 2 en uso: alguien está colocándose el EPP en la Habitación."
    if aforo.get("contador_en_aislamiento", 0) >= aforo.get("aforo_maximo_aislamiento", 2):
        return True, "Zona de aislamiento llena: espera a que alguien salga antes de un nuevo ingreso."
    return False, ""
