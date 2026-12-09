"""Persistencia de la base de datos de rostros autorizados (JSON).

Estructura de cada participante guardado:
{
    "id": "P1",
    "nombre": "Nombre Apellido",
    "fecha_enrolamiento": "2026-08-08T21:30:00",
    "embeddings": [[...], [...], ...]   # embeddings face_recognition/dlib (128-d)
}
"""

import json
import os
from datetime import datetime

import config


# ---------- lectura / escritura del JSON ----------
def _asegurar_carpeta():
    """Crea la carpeta data/ si no existe."""
    os.makedirs(os.path.dirname(config.RUTA_DB_ROSTROS), exist_ok=True)


def cargar_participantes():
    """Carga la lista de participantes del JSON."""
    _asegurar_carpeta()
    if not os.path.exists(config.RUTA_DB_ROSTROS):
        return []
    with open(config.RUTA_DB_ROSTROS, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            # Archivo vacío o corrupto: no se pierde silenciosamente, se avisa.
            raise RuntimeError(
                f"El archivo {config.RUTA_DB_ROSTROS} existe pero no es JSON válido. "
                "Revísalo o bórralo si quieres empezar de cero."
            )


def guardar_participantes(participantes):
    """Guarda la lista completa en el JSON."""
    _asegurar_carpeta()
    # Escritura a archivo temporal + reemplazo atómico, para no corromper el JSON
    # si la aplicación se cierra a mitad de la escritura.
    ruta_tmp = config.RUTA_DB_ROSTROS + ".tmp"
    with open(ruta_tmp, "w", encoding="utf-8") as f:
        json.dump(participantes, f, ensure_ascii=False, indent=2)
    os.replace(ruta_tmp, config.RUTA_DB_ROSTROS)


# ---------- gestión de participantes ----------
def agregar_o_reemplazar_participante(id_participante, nombre, embeddings):
    """Agrega o reemplaza un participante."""
    participantes = cargar_participantes()
    participantes = [p for p in participantes if p["id"] != id_participante]
    participantes.append({
        "id": id_participante,
        "nombre": nombre,
        "fecha_enrolamiento": datetime.now().isoformat(timespec="seconds"),
        "embeddings": embeddings,
    })
    guardar_participantes(participantes)
    return participantes


def eliminar_participante(id_participante):
    """Elimina un participante."""
    participantes = cargar_participantes()
    nuevos = [p for p in participantes if p["id"] != id_participante]
    guardar_participantes(nuevos)
    return nuevos
