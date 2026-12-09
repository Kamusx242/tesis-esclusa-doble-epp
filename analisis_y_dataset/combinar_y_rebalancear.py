"""combinar_y_rebalancear.py — utilidad de dataset: junta varios exports de
Roboflow (ya filtrados/etiquetados, cada uno con tus mismas 3 clases
mascarilla/bata/guantes, pero posiblemente con índices distintos entre sí
-- un dataset puede traer guantes=0, otro guantes=1) en un solo pool,
remapeando cada uno a los índices fijos correctos por NOMBRE de clase, y
después reparte TODO el pool combinado en train/valid/test según el
porcentaje que definas.

Por qué existe: cada export de Roboflow asigna los índices de clase según
el orden en que SU proyecto las tenía -- no puedes asumir un número fijo
igual entre datasets, hay que leer el data.yaml de CADA uno por separado y
remapear por nombre, no por posición.

Asume que las 5 fuentes SOLO tienen tus 3 clases (sin ruido ni clases
extra) -- si alguna trae clases que no son tuyas, el script se detiene y te
avisa cuál, para que primero uses preparar_fuente_externa.py en esa fuente.

Uso:
  1. Completa FUENTES con la ruta de cada uno de tus 5 datasets exportados
     (cada carpeta debe tener su data.yaml adentro).
  2. Ajusta SPLIT_TRAIN/SPLIT_VALID/SPLIT_TEST si quieres otro reparto que
     no sea 70/20/10 (deben sumar 1.0).
  3. Corre el script -- junta todo en CARPETA_SALIDA, ya con índices
     correctos y el reparto final hecho.

Requiere pyyaml.
"""

import glob
import os
import random
import shutil

import yaml

ORDEN_CORRECTO = ["mascarilla", "bata", "guantes"]

# Lista cada uno de tus 5 datasets ya exportados (carpeta que contiene
# data.yaml, y train/images, train/labels, etc. adentro -- no importa en
# qué split hayan quedado ahí, este script los vuelve a repartir todos).
FUENTES = [
    r"C:\Users\USER\OneDrive\Desktop\DataSets nuevos\Extraccion\1",
    r"C:\Users\USER\OneDrive\Desktop\DataSets nuevos\Extraccion\2",
    r"C:\Users\USER\OneDrive\Desktop\DataSets nuevos\Extraccion\3",
    r"C:\Users\USER\OneDrive\Desktop\DataSets nuevos\Extraccion\4",
    r"C:\Users\USER\OneDrive\Desktop\DataSets nuevos\Extraccion\5",
    r"C:\Users\USER\OneDrive\Desktop\DataSets nuevos\Extraccion\6",
    r"C:\Users\USER\OneDrive\Desktop\DataSets nuevos\Extraccion\7",
]

CARPETA_SALIDA = r"C:\Users\USER\OneDrive\Desktop\Tesis\Tesis\Objetivo_2\dataset_final_combinado"

SPLIT_TRAIN = 0.70
SPLIT_VALID = 0.20
SPLIT_TEST = 0.10

SPLITS_ORIGEN = ["train", "valid", "test"]  # splits a buscar DENTRO de cada fuente, da igual cómo venían
EXTENSIONES_IMAGEN = (".jpg", ".jpeg", ".png")

random.seed(42)  # misma repartición si lo vuelves a correr, para poder comparar


def recolectar_pares(carpeta_fuente, prefijo):
    """Lee el data.yaml de una fuente, remapea sus labels a ORDEN_CORRECTO,
    y devuelve lista de (ruta_img_original, contenido_txt_remapeado, nombre_salida_base).
    Devuelve None si la fuente trae clases que no son tuyas (señal de error)."""
    ruta_yaml = os.path.join(carpeta_fuente, "data.yaml")
    if not os.path.exists(ruta_yaml):
        print(f"AVISO: no se encontró data.yaml en {carpeta_fuente}, se omite esta fuente.")
        return []

    with open(ruta_yaml, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    nombres_fuente = data["names"]

    faltantes = [n for n in nombres_fuente if n not in ORDEN_CORRECTO]
    if faltantes:
        print(f"ERROR en {carpeta_fuente}: tiene clases que no son tuyas: {faltantes}")
        print("Este script asume que las 5 fuentes SOLO tienen mascarilla/bata/guantes.")
        print("Usa primero preparar_fuente_externa.py en esa fuente para limpiarla.")
        return None

    pares = []
    for split in SPLITS_ORIGEN:
        labels_dir = os.path.join(carpeta_fuente, split, "labels")
        imgs_dir = os.path.join(carpeta_fuente, split, "images")
        if not os.path.isdir(labels_dir):
            continue

        for ruta_txt in glob.glob(os.path.join(labels_dir, "*.txt")):
            with open(ruta_txt, "r", encoding="utf-8") as f:
                lineas = [l.strip().split() for l in f if l.strip()]

            nuevas_lineas = []
            for partes in lineas:
                idx_viejo = int(partes[0])
                nombre_clase = nombres_fuente[idx_viejo]
                idx_nuevo = ORDEN_CORRECTO.index(nombre_clase)
                partes[0] = str(idx_nuevo)
                nuevas_lineas.append(" ".join(partes))

            contenido = "\n".join(nuevas_lineas) + "\n" if nuevas_lineas else ""

            nombre_base = os.path.splitext(os.path.basename(ruta_txt))[0]
            ruta_img = None
            for ext in EXTENSIONES_IMAGEN:
                candidata = os.path.join(imgs_dir, nombre_base + ext)
                if os.path.exists(candidata):
                    ruta_img = candidata
                    break
            if ruta_img is None:
                continue  # sin imagen emparejada, se omite

            pares.append((ruta_img, contenido, f"{prefijo}{nombre_base}"))

    return pares


def main():
    assert abs(SPLIT_TRAIN + SPLIT_VALID + SPLIT_TEST - 1.0) < 1e-6, "Los 3 splits deben sumar 1.0"

    todos_los_pares = []
    for i, carpeta_fuente in enumerate(FUENTES, start=1):
        prefijo = f"fuente{i}_"
        pares = recolectar_pares(carpeta_fuente, prefijo)
        if pares is None:
            print(f"\nDeteniendo: revisa {carpeta_fuente} antes de continuar.")
            return
        print(f"{carpeta_fuente}: {len(pares)} imágenes recolectadas")
        todos_los_pares.extend(pares)

    print(f"\nTotal combinado: {len(todos_los_pares)} imágenes")
    if not todos_los_pares:
        print("No se recolectó ninguna imagen -- revisa las rutas en FUENTES.")
        return

    random.shuffle(todos_los_pares)
    n = len(todos_los_pares)
    n_train = int(n * SPLIT_TRAIN)
    n_valid = int(n * SPLIT_VALID)

    asignacion = (
        [("train", p) for p in todos_los_pares[:n_train]]
        + [("valid", p) for p in todos_los_pares[n_train:n_train + n_valid]]
        + [("test", p) for p in todos_los_pares[n_train + n_valid:]]
    )

    conteo_split = {"train": 0, "valid": 0, "test": 0}
    for split_destino, (ruta_img, contenido, nombre_salida) in asignacion:
        destino_imgs = os.path.join(CARPETA_SALIDA, split_destino, "images")
        destino_labels = os.path.join(CARPETA_SALIDA, split_destino, "labels")
        os.makedirs(destino_imgs, exist_ok=True)
        os.makedirs(destino_labels, exist_ok=True)

        ext = os.path.splitext(ruta_img)[1]
        shutil.copy2(ruta_img, os.path.join(destino_imgs, nombre_salida + ext))
        with open(os.path.join(destino_labels, nombre_salida + ".txt"), "w", encoding="utf-8") as f:
            f.write(contenido)

        conteo_split[split_destino] += 1

    print(f"\nReparto final: train={conteo_split['train']}  valid={conteo_split['valid']}  test={conteo_split['test']}")
    print(f"Resultado en: {CARPETA_SALIDA}")
    print("Corre balance_dataset.py sobre esta carpeta para confirmar el balance de clases final.")


if __name__ == "__main__":
    main()
