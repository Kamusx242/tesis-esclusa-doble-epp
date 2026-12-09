"""Ficha de registro automática — Dimensión 1 (reconocimiento facial).

Escribe una fila por cada intento registrado manualmente por el
investigador, en ficha_registro_esclusa1.csv. Columna `distancia_score`:
distancia euclidiana (face_recognition/dlib), menor = mejor.
"""

import csv
import os
from datetime import datetime

import config

# ---------- columnas del CSV ----------
CAMPOS = [
    "evento_id",
    "timestamp",
    "participante_id",
    "es_autorizado",
    "medio_presentacion",
    "condicion_iluminacion",
    "lux_medido",
    "condicion_distancia",
    "distancia_metros_medida",
    "repeticion",
    "resultado_sistema",
    "distancia_score",
    "umbral_usado",
    "tiempo_respuesta_ms",
    "coincide_con_esperado",
    "prueba_de_vida",
    "observaciones",
]

# medio_presentacion: variable distinta de es_autorizado — indica si la
# presentación fue en vivo o con foto/pantalla (prueba de vida, exploratorio).
MEDIO_EN_VIVO = "en_vivo"
MEDIO_FOTO_PANTALLA = "foto_pantalla"


# ---------- utilidades internas ----------
def _asegurar_archivo():
    """Crea el CSV si no existe."""
    os.makedirs(os.path.dirname(config.RUTA_CSV_EVENTOS), exist_ok=True)
    if not os.path.exists(config.RUTA_CSV_EVENTOS):
        with open(config.RUTA_CSV_EVENTOS, "w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=CAMPOS).writeheader()


def _siguiente_evento_id():
    """Calcula el próximo evento_id."""
    _asegurar_archivo()
    with open(config.RUTA_CSV_EVENTOS, "r", encoding="utf-8") as f:
        filas = sum(1 for _ in f) - 1  # descuenta el encabezado
    return max(filas, 0) + 1


def _advertencia_consistencia_condiciones(condicion_iluminacion, lux_medido, condicion_distancia, distancia_metros_medida):
    """Devuelve un aviso si la etiqueta elegida no coincide con el valor medido
    (umbrales de config.py). No bloquea el registro."""
    avisos = []

    if condicion_iluminacion == "Buena" and lux_medido is not None and lux_medido < config.LUX_UMBRAL_BUENA_MIN:
        avisos.append(
            f"AVISO: se marcó 'Buena' pero el lux medido ({lux_medido}) está por debajo "
            f"del umbral de referencia ({config.LUX_UMBRAL_BUENA_MIN})."
        )
    if condicion_iluminacion == "Baja" and lux_medido is not None and lux_medido > config.LUX_UMBRAL_BAJA_MAX:
        avisos.append(
            f"AVISO: se marcó 'Baja' pero el lux medido ({lux_medido}) está por encima "
            f"del umbral de referencia ({config.LUX_UMBRAL_BAJA_MAX})."
        )
    return " | ".join(avisos)


# ---------- registro de un intento ----------
def registrar_evento(
    participante_id,
    es_autorizado,
    resultado_sistema,
    distancia_score,
    tiempo_respuesta_ms,
    medio_presentacion=MEDIO_EN_VIVO,
    condicion_iluminacion=None,
    lux_medido=None,
    condicion_distancia=None,
    distancia_metros_medida=None,
    repeticion=None,
    prueba_de_vida=None,
    observaciones="",
):
    """Agrega una fila al CSV. `coincide_con_esperado` se calcula automáticamente.

    `medio_presentacion`: en_vivo o foto_pantalla (independiente de
    es_autorizado). `lux_medido`/`distancia_metros_medida`: valores medidos
    con luxómetro/cinta métrica. `prueba_de_vida`: resultado del módulo
    exploratorio de liveness; no participa en `coincide_con_esperado`.
    """
    _asegurar_archivo()

    coincide_con_esperado = bool(es_autorizado) == (resultado_sistema == "aceptado")

    aviso_consistencia = _advertencia_consistencia_condiciones(
        condicion_iluminacion, lux_medido, condicion_distancia, distancia_metros_medida
    )
    if aviso_consistencia:
        observaciones = f"{observaciones} | {aviso_consistencia}".strip(" |")

    fila = {
        "evento_id": _siguiente_evento_id(),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "participante_id": participante_id or "",
        "es_autorizado": es_autorizado,
        "medio_presentacion": medio_presentacion or "",
        "condicion_iluminacion": condicion_iluminacion or "",
        "lux_medido": lux_medido if lux_medido is not None else "",
        "condicion_distancia": condicion_distancia or "",
        "distancia_metros_medida": distancia_metros_medida if distancia_metros_medida is not None else "",
        "repeticion": repeticion if repeticion is not None else "",
        "resultado_sistema": resultado_sistema,
        "distancia_score": round(distancia_score, 4) if distancia_score is not None else "",
        "umbral_usado": config.UMBRAL_DISTANCIA_FACIAL,
        "tiempo_respuesta_ms": round(tiempo_respuesta_ms, 1) if tiempo_respuesta_ms is not None else "",
        "coincide_con_esperado": coincide_con_esperado,
        "prueba_de_vida": "" if prueba_de_vida is None else prueba_de_vida,
        "observaciones": observaciones,
    }

    with open(config.RUTA_CSV_EVENTOS, "a", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=CAMPOS).writerow(fila)

    return fila
