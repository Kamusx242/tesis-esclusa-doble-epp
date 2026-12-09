"""verificar_clases_visual.py — utilidad de QC visual: toma una MUESTRA de
imágenes de cada una de las 5 fuentes ya combinadas por
combinar_y_rebalancear.py (identificadas por su prefijo fuente1_ .. fuente5_)
y dibuja encima las cajas con su clase y color, para que puedas confirmar A
OJO que el remapeo de índices fue correcto -- osea que la caja que dice
"guantes" de verdad está sobre un guante, la de "mascarilla" sobre una
mascarilla, etc., en CADA fuente por separado.

Por qué hace falta esto y no basta con balance_dataset.py: los conteos
numéricos (cuántas cajas de cada clase hay) pueden verse perfectamente
normales incluso si una fuente quedó mal remapeada (ej. guantes y bata
invertidos) -- el número de cajas no cambia, solo a qué clase quedaron
apuntando. Solo mirando la imagen con la caja dibujada se nota ese error.

No modifica nada del dataset combinado -- solo COPIA una muestra pequeña con
las cajas dibujadas encima a CARPETA_REVISION, organizada en una subcarpeta
por fuente, para que las revises una por una.

Uso:
  1. Ajusta CARPETA_DATASET a la CARPETA_SALIDA que usaste en
     combinar_y_rebalancear.py (el dataset ya combinado y repartido).
  2. Ajusta CARPETA_REVISION si quieres otro destino.
  3. Ajusta N_POR_FUENTE si quieres más o menos imágenes de muestra por
     fuente (por defecto 6).
  4. Corre el script y revisa las imágenes en CARPETA_REVISION/fuente1,
     fuente2, etc.

Requiere Pillow (PIL).
"""

import glob
import os
import random
import re

from PIL import Image, ImageDraw, ImageFont

CARPETA_DATASET = r"C:\Users\USER\OneDrive\Desktop\Tesis\Tesis\Objetivo_2\dataset_final_combinado"
CARPETA_REVISION = r"C:\Users\USER\OneDrive\Desktop\Tesis\Tesis\Objetivo_2\revision_visual_fuentes"

N_POR_FUENTE = 6  # cuántas imágenes de muestra sacar de cada fuente

ORDEN_CORRECTO = ["mascarilla", "bata", "guantes"]

# Un color distinto y bien contrastante por clase, para que de un vistazo
# sepas cuál caja es cuál sin tener que leer el texto.
COLORES = {
    "mascarilla": (255, 0, 0),     # rojo
    "bata": (0, 200, 0),           # verde
    "guantes": (30, 100, 255),     # azul
}

SPLITS = ["train", "valid", "test"]
EXTENSIONES_IMAGEN = (".jpg", ".jpeg", ".png")

random.seed(7)


def dibujar_cajas(ruta_img, ruta_txt, ruta_salida):
    """Abre la imagen, dibuja encima las cajas de su .txt (coordenadas YOLO
    normalizadas) con el nombre de la clase y su color, y guarda el
    resultado en ruta_salida."""
    img = Image.open(ruta_img).convert("RGB")
    ancho, alto = img.size
    draw = ImageDraw.Draw(img)

    try:
        fuente_texto = ImageFont.truetype("DejaVuSans-Bold.ttf", max(14, ancho // 60))
    except OSError:
        fuente_texto = ImageFont.load_default()

    if os.path.exists(ruta_txt):
        with open(ruta_txt, "r", encoding="utf-8") as f:
            lineas = [l.strip().split() for l in f if l.strip()]
    else:
        lineas = []

    if not lineas:
        # Negativo real (txt vacío o ausente) -- lo marcamos para que sepas
        # que esta imagen no debería tener ninguna caja, no que falló algo.
        draw.rectangle([0, 0, ancho - 1, alto - 1], outline=(200, 200, 0), width=4)
        draw.text((10, 10), "SIN ANOTACIONES (negativo)", fill=(200, 200, 0), font=fuente_texto)
        img.save(ruta_salida, quality=90)
        return

    for partes in lineas:
        idx = int(partes[0])
        if idx < 0 or idx >= len(ORDEN_CORRECTO):
            nombre_clase = f"INDICE_INVALIDO({idx})"
            color = (255, 0, 255)
        else:
            nombre_clase = ORDEN_CORRECTO[idx]
            color = COLORES.get(nombre_clase, (255, 255, 255))

        xc, yc, w, h = (float(v) for v in partes[1:5])
        x1 = (xc - w / 2) * ancho
        y1 = (yc - h / 2) * alto
        x2 = (xc + w / 2) * ancho
        y2 = (yc + h / 2) * alto

        draw.rectangle([x1, y1, x2, y2], outline=color, width=4)
        # Fondo detrás del texto para que se lea bien sobre cualquier imagen.
        texto = nombre_clase
        bbox_texto = draw.textbbox((x1, max(0, y1 - 22)), texto, font=fuente_texto)
        draw.rectangle(bbox_texto, fill=color)
        draw.text((x1, max(0, y1 - 22)), texto, fill=(255, 255, 255), font=fuente_texto)

    img.save(ruta_salida, quality=90)


def extraer_fuente(nombre_archivo):
    """Saca el prefijo fuenteN_ del nombre de archivo, ej. 'fuente3_img001.jpg' -> 'fuente3'."""
    m = re.match(r"(fuente\d+)_", nombre_archivo)
    return m.group(1) if m else "sin_prefijo"


def main():
    if not os.path.isdir(CARPETA_DATASET):
        print(f"ERROR: no existe la carpeta {CARPETA_DATASET}")
        print("Ajusta CARPETA_DATASET a la salida de combinar_y_rebalancear.py.")
        return

    # Recolectamos TODOS los pares (imagen, label) de todos los splits,
    # agrupados por fuente, para poder samplear parejo entre las 5.
    por_fuente = {}
    for split in SPLITS:
        imgs_dir = os.path.join(CARPETA_DATASET, split, "images")
        labels_dir = os.path.join(CARPETA_DATASET, split, "labels")
        if not os.path.isdir(imgs_dir):
            continue

        for ruta_img in glob.glob(os.path.join(imgs_dir, "*")):
            if not ruta_img.lower().endswith(EXTENSIONES_IMAGEN):
                continue
            nombre_base = os.path.splitext(os.path.basename(ruta_img))[0]
            ruta_txt = os.path.join(labels_dir, nombre_base + ".txt")
            fuente = extraer_fuente(os.path.basename(ruta_img))
            por_fuente.setdefault(fuente, []).append((ruta_img, ruta_txt))

    if not por_fuente:
        print("No se encontró ninguna imagen -- revisa CARPETA_DATASET.")
        return

    print(f"Fuentes encontradas: {sorted(por_fuente.keys())}\n")

    total_copiadas = 0
    for fuente, pares in sorted(por_fuente.items()):
        muestra = random.sample(pares, min(N_POR_FUENTE, len(pares)))
        destino_fuente = os.path.join(CARPETA_REVISION, fuente)
        os.makedirs(destino_fuente, exist_ok=True)

        for ruta_img, ruta_txt in muestra:
            nombre_salida = os.path.basename(ruta_img)
            ruta_salida = os.path.join(destino_fuente, nombre_salida)
            try:
                dibujar_cajas(ruta_img, ruta_txt, ruta_salida)
                total_copiadas += 1
            except Exception as e:
                print(f"AVISO: no se pudo procesar {ruta_img}: {e}")

        print(f"{fuente}: {len(pares)} imágenes totales en el dataset, {len(muestra)} copiadas para revisión")

    print(f"\nTotal copiadas con cajas dibujadas: {total_copiadas}")
    print(f"Revísalas en: {CARPETA_REVISION}")
    print("\nPor cada fuente, confirma a ojo:")
    print("  - la caja 'mascarilla' (rojo) está sobre una mascarilla real")
    print("  - la caja 'bata' (verde) está sobre una bata real")
    print("  - la caja 'guantes' (azul) está sobre un guante real")
    print("  - las imágenes marcadas 'SIN ANOTACIONES' de verdad no tienen EPP visible")
    print("Si alguna fuente muestra las clases cruzadas/invertidas, avísame cuál para revisar su data.yaml original.")


if __name__ == "__main__":
    main()
