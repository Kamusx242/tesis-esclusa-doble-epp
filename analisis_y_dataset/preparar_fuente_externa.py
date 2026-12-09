"""preparar_fuente_externa.py — utilidad de dataset: prepara en UN SOLO paso
un export externo de Roboflow (que puede traer MÁS clases de las tuyas, en
CUALQUIER orden/índice, y con nombres en inglés) para integrarlo a tu
dataset combinado de 3 clases fijas [mascarilla, bata, guantes]. Córrelo
sobre cada fuente externa antes de combinar_y_rebalancear.py.

Lee el índice de cada clase SIEMPRE desde el data.yaml de ESTE export --
nunca un número fijo a mano, por eso no importa si un dataset usa 0=guante
y otro 1=guante, cada export se lee con su propio mapa de nombres.

Cómo se usa: completa MAPEO_CLASES con TODAS las clases que aparecen en el
data.yaml de la fuente (el script te avisa si te falta alguna, no procesa
nada hasta que estén todas). Para cada nombre de clase de la fuente,
decides una de 3 acciones:

  - El nombre de una de tus 3 clases reales (ej. "mascarilla", "bata",
    "guantes") -> esa clase se conserva, remapeada al índice correcto.
  - "NEGATIVO" -> es un negativo deliberado de alguna de tus clases (ej.
    "hand"/"No-Gloves" como negativo de guantes) -- esas cajas se quitan, y
    si la imagen se queda sin ninguna caja real, se conserva con .txt
    vacío (negativo real, no se pierde la imagen).
  - "DESCARTAR" -> es ruido sin relación confiable con tus clases (ej.
    shoe_cover, goggles sin certeza de que no haya mascarilla sin
    etiquetar) -- esas cajas se quitan, y si la imagen se queda sin
    ninguna caja real, la imagen se saca del resultado (no se confía como
    negativo, por si la ausencia es solo falta de etiquetado de la fuente
    original).

No modifica el export original -- copia el resultado ya limpio a
CARPETA_SALIDA, para que puedas volver a ajustar MAPEO_CLASES y re-correrlo
sin riesgo si algo no quedó como esperabas.

Ajusta las rutas y MAPEO_CLASES antes de correrlo. Requiere pyyaml.
"""

import glob
import os
import shutil

import yaml

CARPETA_DATASET = r"C:\Users\USER\OneDrive\Desktop\Tesis\Tesis\Objetivo_2\export_roboflow"
CARPETA_SALIDA = r"C:\Users\USER\OneDrive\Desktop\Tesis\Tesis\Objetivo_2\fuente_lista_para_integrar"

# 2026-11-05: cámbialo en CADA corrida si vas a reutilizar la misma
# CARPETA_SALIDA para varias fuentes distintas (ej. "glovehand_",
# "gloves_nogloves_", "misfotos_") -- se antepone a cada nombre de archivo
# copiado, para que nunca se pisen 2 imágenes de fuentes distintas que por
# casualidad se llamen igual (ej. "img001.jpg" en ambas). De paso te queda
# trazable de qué fuente vino cada imagen.
PREFIJO_FUENTE = "fuente1_"

ORDEN_CORRECTO = ["mascarilla", "bata", "guantes"]  # mismo orden fijo de siempre

# Completa con CADA clase que liste el data.yaml de la fuente -- el script
# avisa si falta alguna antes de procesar nada. Ejemplo para una fuente de
# glove/hand con algo de ruido mezclado:
MAPEO_CLASES = {
    "glove": "guantes",
    "hand": "NEGATIVO",
    "shoe_cover": "DESCARTAR",
}

SPLITS = ["train", "valid", "test"]
EXTENSIONES_IMAGEN = (".jpg", ".jpeg", ".png")


def main():
    ruta_yaml = os.path.join(CARPETA_DATASET, "data.yaml")
    if not os.path.exists(ruta_yaml):
        print(f"ERROR: no se encontró {ruta_yaml}")
        print("Ajusta CARPETA_DATASET a la carpeta del export (la que contiene data.yaml).")
        return

    with open(ruta_yaml, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    nombres_fuente = data["names"]

    faltantes = [n for n in nombres_fuente if n not in MAPEO_CLASES]
    if faltantes:
        print(f"ERROR: estas clases de la fuente no están en MAPEO_CLASES: {faltantes}")
        print(f"Clases completas de la fuente: {nombres_fuente}")
        print("Agrega cada una (una de tus 3 reales, 'NEGATIVO' o 'DESCARTAR') antes de correr.")
        return

    for accion in MAPEO_CLASES.values():
        if accion not in ("NEGATIVO", "DESCARTAR") and accion not in ORDEN_CORRECTO:
            print(f"ERROR: acción inválida '{accion}' en MAPEO_CLASES")
            print(f"Debe ser 'NEGATIVO', 'DESCARTAR', o una de {ORDEN_CORRECTO}")
            return

    print(f"Clases de la fuente: {nombres_fuente}")
    print(f"Mapeo aplicado: {MAPEO_CLASES}\n")

    total_conservadas = 0
    total_negativas = 0
    total_descartadas = 0

    for split in SPLITS:
        labels_dir = os.path.join(CARPETA_DATASET, split, "labels")
        imgs_dir = os.path.join(CARPETA_DATASET, split, "images")
        if not os.path.isdir(labels_dir):
            continue

        destino_labels = os.path.join(CARPETA_SALIDA, split, "labels")
        destino_imgs = os.path.join(CARPETA_SALIDA, split, "images")
        os.makedirs(destino_labels, exist_ok=True)
        os.makedirs(destino_imgs, exist_ok=True)

        for ruta_txt in glob.glob(os.path.join(labels_dir, "*.txt")):
            with open(ruta_txt, "r", encoding="utf-8") as f:
                lineas = [l.strip().split() for l in f if l.strip()]

            nombre_base = os.path.splitext(os.path.basename(ruta_txt))[0]
            ruta_img = None
            for ext in EXTENSIONES_IMAGEN:
                candidata = os.path.join(imgs_dir, nombre_base + ext)
                if os.path.exists(candidata):
                    ruta_img = candidata
                    break

            nuevas_lineas = []
            tuvo_descarte = False

            for partes in lineas:
                idx_viejo = int(partes[0])
                nombre_clase = nombres_fuente[idx_viejo]
                accion = MAPEO_CLASES[nombre_clase]

                if accion == "DESCARTAR":
                    tuvo_descarte = True
                elif accion == "NEGATIVO":
                    pass  # se quita la línea, no cuenta como ruido ni como caja real
                else:
                    idx_nuevo = ORDEN_CORRECTO.index(accion)
                    partes[0] = str(idx_nuevo)
                    nuevas_lineas.append(" ".join(partes))

            nombre_txt_salida = PREFIJO_FUENTE + os.path.basename(ruta_txt)
            nombre_img_salida = PREFIJO_FUENTE + os.path.basename(ruta_img) if ruta_img else None

            if nuevas_lineas:
                # Tiene al menos una caja real -> se conserva con sus cajas remapeadas.
                with open(os.path.join(destino_labels, nombre_txt_salida), "w", encoding="utf-8") as f:
                    f.write("\n".join(nuevas_lineas) + "\n")
                if ruta_img:
                    shutil.copy2(ruta_img, os.path.join(destino_imgs, nombre_img_salida))
                total_conservadas += 1
            elif tuvo_descarte:
                # Sin cajas reales, y tocó alguna clase de ruido -> no se confía como negativo.
                total_descartadas += 1
                continue
            else:
                # Sin cajas reales (vacía de origen, o solo tenía clases NEGATIVO) -> negativo real.
                open(os.path.join(destino_labels, nombre_txt_salida), "w", encoding="utf-8").close()
                if ruta_img:
                    shutil.copy2(ruta_img, os.path.join(destino_imgs, nombre_img_salida))
                total_negativas += 1

    print(f"Imágenes con cajas reales conservadas: {total_conservadas}")
    print(f"Imágenes convertidas a negativo real (.txt vacío): {total_negativas}")
    print(f"Imágenes descartadas (tocaron alguna clase de ruido, no confiables como negativo): {total_descartadas}")
    print(f"\nResultado listo en: {CARPETA_SALIDA}")
    print("Súbelo directo a Data_set_final con 'Select Folder' -- ya viene con tus 3 clases bien identificadas.")


if __name__ == "__main__":
    main()
