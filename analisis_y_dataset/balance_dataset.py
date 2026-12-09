"""balance_dataset.py — utilidad de dataset: audita el balance de clases
(mascarilla, bata, guantes) sobre train/valid/test de dataset_final_combinado,
y en particular cuántas imágenes son NEGATIVOS explícitos de "guantes" (tienen
mascarilla/bata pero ninguna caja de guantes, o no tienen nada) -- esa es la
métrica clave para ver si el hueco de "mano desnuda" que causó el bug de
detección ya se tapó o sigue igual de chico. Corre esto después de
combinar_y_rebalancear.py. No es parte del pipeline de interfaz_epp.py.

Ajusta CARPETA_DATASET a tu carpeta real antes de correrlo.
"""

import glob
import os
from collections import Counter

CARPETA_DATASET = r"C:\Users\USER\OneDrive\Desktop\Tesis\Tesis\Objetivo_2\dataset_final_combinado"

# Mismo orden fijo que usa todo el pipeline (dataset_combinado_filtrado,
# ValidadorEPP) -- índice = posición en esta lista.
NOMBRES_CLASE = ["mascarilla", "bata", "guantes"]
IDX_GUANTES = NOMBRES_CLASE.index("guantes")

SPLITS = ["train", "valid", "test"]


def analizar_split(carpeta_split):
    labels_dir = os.path.join(carpeta_split, "labels")
    if not os.path.isdir(labels_dir):
        return None

    archivos = glob.glob(os.path.join(labels_dir, "*.txt"))
    instancias = Counter()                      # cajas totales por clase
    imagenes_con_clase = Counter()               # imágenes donde aparece cada clase (>=1 caja)
    imagenes_vacias = 0                          # .txt sin ninguna línea (negativo total)
    imagenes_sin_guantes = 0                     # negativo específico de "guantes"

    for ruta in archivos:
        with open(ruta, "r", encoding="utf-8") as f:
            lineas = [l.strip().split() for l in f if l.strip()]

        if not lineas:
            imagenes_vacias += 1
            imagenes_sin_guantes += 1
            continue

        clases_presentes = set()
        for partes in lineas:
            idx = int(partes[0])
            instancias[idx] += 1
            clases_presentes.add(idx)

        for idx in clases_presentes:
            imagenes_con_clase[idx] += 1

        if IDX_GUANTES not in clases_presentes:
            imagenes_sin_guantes += 1

    return {
        "total_imagenes": len(archivos),
        "instancias": instancias,
        "imagenes_con_clase": imagenes_con_clase,
        "imagenes_vacias": imagenes_vacias,
        "imagenes_sin_guantes": imagenes_sin_guantes,
    }


def imprimir_reporte(nombre_split, r):
    if r is None:
        print(f"\n--- {nombre_split}: no existe (carpeta labels no encontrada) ---")
        return

    print(f"\n--- {nombre_split}: {r['total_imagenes']} imágenes ---")
    print("Instancias (cajas) por clase:")
    for idx, nombre in enumerate(NOMBRES_CLASE):
        n_inst = r["instancias"].get(idx, 0)
        n_img = r["imagenes_con_clase"].get(idx, 0)
        print(f"  {nombre:12s}: {n_inst:5d} cajas  en  {n_img:5d} imágenes")

    pct_sin_guantes = (
        100 * r["imagenes_sin_guantes"] / r["total_imagenes"] if r["total_imagenes"] else 0
    )
    print(
        f"  Negativos de 'guantes' (sin ninguna caja de guantes): "
        f"{r['imagenes_sin_guantes']} imágenes ({pct_sin_guantes:.1f}%)"
    )
    print(f"  Imágenes totalmente vacías (sin ninguna anotación): {r['imagenes_vacias']}")


def main():
    if not os.path.isdir(CARPETA_DATASET):
        print(f"ERROR: no existe la carpeta {CARPETA_DATASET}")
        print("Ajusta CARPETA_DATASET al inicio del script antes de correrlo.")
        return

    totales = {
        "total_imagenes": 0,
        "instancias": Counter(),
        "imagenes_con_clase": Counter(),
        "imagenes_vacias": 0,
        "imagenes_sin_guantes": 0,
    }

    for split in SPLITS:
        r = analizar_split(os.path.join(CARPETA_DATASET, split))
        imprimir_reporte(split, r)
        if r is not None:
            totales["total_imagenes"] += r["total_imagenes"]
            totales["instancias"] += r["instancias"]
            totales["imagenes_con_clase"] += r["imagenes_con_clase"]
            totales["imagenes_vacias"] += r["imagenes_vacias"]
            totales["imagenes_sin_guantes"] += r["imagenes_sin_guantes"]

    print("\n================ TOTAL (train+valid+test) ================")
    imprimir_reporte("TOTAL", totales)

    print(
        "\nNota: 'negativos de guantes' aquí es a nivel de imagen completa "
        "(no detecta el caso específico 'una mano sí, una mano no' dentro de "
        "la MISMA imagen -- para eso hay que revisarlo a mano, esto solo te "
        "dice cuántas imágenes no tienen guantes puestos para nada)."
    )


if __name__ == "__main__":
    main()
