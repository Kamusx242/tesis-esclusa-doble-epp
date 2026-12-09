"""Generación automática del reporte en Excel — Dimensiones 2 y 3 (esclusa 2,
colocación y retiro de EPP). Mismo criterio que generar_reporte_excel.py de
Objetivo 1: lee el CSV formal (nunca el de producción) y reutiliza los
cálculos de indicadores_dimension2y3.py, para que el Excel y el resumen de
consola nunca puedan quedar desincronizados.

Hojas que genera:
  1. "Dimensión 2 (Ingreso)" — indicadores globales (variable independiente +
     dependiente) con gráfico de matriz de confusión, precisión por prenda
     (mascarilla/bata/guantes) con su gráfico, tiempo de respuesta, y
     desglose por participante con gráfico de % de precisión general.
  2. "Dimensión 3 (Egreso)"  — misma estructura que la hoja anterior, para
     esclusa="egreso".
  3. "Control secuencial"   — resumen de los eventos esclusa=
     "control_no_autorizado" (% bloqueado correctamente, tiempo de
     respuesta). NO es parte de Dimensión 2/3, es una pregunta distinta
     (ver indicadores_dimension2y3.py).
  4. "Datos crudos"         — tabla nativa de Excel con TODAS las filas del
     CSV tal cual (incluye las valido=False, a diferencia de los cálculos de
     las otras hojas, que las excluyen) — para poder auditar manualmente.

Uso como script:
    python generar_reporte_excel_epp.py data/ficha_registro_esclusa2.csv

Uso como función:
    from generar_reporte_excel_epp import generar_reporte
    ruta_salida = generar_reporte("data/ficha_registro_esclusa2.csv")
"""

import csv
import os
import sys
from datetime import datetime

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from indicadores_dimension2y3 import PRENDAS, calcular_control_secuencial, calcular_indicadores

_RELLENO_ENCABEZADO = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_FUENTE_ENCABEZADO = Font(color="FFFFFF", bold=True)
_FUENTE_TITULO = Font(bold=True, size=13)
_FUENTE_NOTA = Font(italic=True, size=9, color="808080")


# ---------- estilos y utilidades de escritura en Excel ----------
def _autoajustar_columnas(ws, ancho_min=10, ancho_max=45):
    for columna in ws.columns:
        letra = get_column_letter(columna[0].column)
        largo = max((len(str(c.value)) for c in columna if c.value is not None), default=0)
        ws.column_dimensions[letra].width = max(ancho_min, min(ancho_max, largo + 2))


def _escribir_tabla(ws, encabezados, filas, fila_inicio=1, nombre_tabla=None):
    """Igual que en generar_reporte_excel.py (Objetivo 1): escribe
    encabezados+filas y las convierte en Tabla nativa de Excel. Devuelve la
    fila siguiente a la última escrita."""
    for j, encabezado in enumerate(encabezados, start=1):
        celda = ws.cell(row=fila_inicio, column=j, value=encabezado)
        celda.font = _FUENTE_ENCABEZADO
        celda.fill = _RELLENO_ENCABEZADO
        celda.alignment = Alignment(horizontal="center")

    for i, fila in enumerate(filas, start=1):
        for j, encabezado in enumerate(encabezados, start=1):
            ws.cell(row=fila_inicio + i, column=j, value=fila.get(encabezado, ""))

    fila_fin = fila_inicio + len(filas)
    if filas and nombre_tabla:
        rango = f"{get_column_letter(1)}{fila_inicio}:{get_column_letter(len(encabezados))}{fila_fin}"
        tabla = Table(displayName=nombre_tabla, ref=rango)
        tabla.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showFirstColumn=False)
        ws.add_table(tabla)

    return fila_fin + 2


def _grafico_barras(ws, titulo, eje_y, datos_ref, cat_ref, celda_destino, ancho=None):
    grafico = BarChart()
    grafico.type = "col"
    grafico.title = titulo
    grafico.y_axis.title = eje_y
    grafico.add_data(datos_ref, titles_from_data=True)
    grafico.set_categories(cat_ref)
    grafico.legend = None
    if ancho:
        grafico.width = ancho
    ws.add_chart(grafico, celda_destino)


# ---------- hoja: Dimensión 2 / 3 ----------
def _tabla_indicadores_bloque(direccion, bloque):
    """Convierte un bloque de _bloque_confusion_global() (de
    indicadores_dimension2y3.py) en filas legibles."""
    vd = bloque["variable_dependiente"]
    etiqueta_dim = "Dimensión 2 (colocación de EPP)" if direccion == "ingreso" else "Dimensión 3 (retiro de EPP)"
    return [
        {"Indicador": "n total de eventos", "Valor": bloque["n_total"]},
        {"Indicador": "n completo / incompleto", "Valor": f"{bloque['n_completo']} / {bloque['n_incompleto']}"},
        {"Indicador": f"— Variable independiente: {etiqueta_dim} —", "Valor": ""},
        {"Indicador": "% precisión general (plan)", "Valor": bloque["precision_general_pct"]},
        {"Indicador": "% aceptaciones correctas (plan)", "Valor": bloque["aceptaciones_correctas_pct"]},
        {"Indicador": "% falsos rechazos (plan)", "Valor": bloque["falsos_rechazos_pct"]},
        {"Indicador": "% rechazos correctos (complementario)", "Valor": bloque["rechazos_correctos_pct"]},
        {"Indicador": "% falsas aceptaciones (complementario)", "Valor": bloque["falsas_aceptaciones_pct"]},
        {"Indicador": "conteo: aceptaciones correctas", "Valor": bloque["conteos"]["aceptaciones_correctas"]},
        {"Indicador": "conteo: falsos rechazos", "Valor": bloque["conteos"]["falsos_rechazos"]},
        {"Indicador": "conteo: rechazos correctos", "Valor": bloque["conteos"]["rechazos_correctos"]},
        {"Indicador": "conteo: falsas aceptaciones", "Valor": bloque["conteos"]["falsas_aceptaciones"]},
        {"Indicador": "— Variable dependiente: Cumplimiento del protocolo —", "Valor": ""},
        {"Indicador": "% que cumple el protocolo (plan)", "Valor": vd["pct_cumplimiento_protocolo"]},
        {"Indicador": "N° de incumplimientos detectados (plan)", "Valor": vd["n_incumplimientos"]},
    ]


def _hoja_dimension(wb, nombre_hoja, direccion, bloque):
    ws = wb.create_sheet(nombre_hoja)
    ws["A1"] = f"Indicadores {nombre_hoja} — esclusa 2"
    ws["A1"].font = _FUENTE_TITULO

    if bloque["n_incompleto_sin_prenda_legacy"]:
        ws["A2"] = (
            f"AVISO: {bloque['n_incompleto_sin_prenda_legacy']} fila(s) con escenario 'incompleto' "
            "legacy (sin prenda específica) -- excluidas del desglose por prenda, incluidas en el "
            "cumplimiento global."
        )
        ws["A2"].font = _FUENTE_NOTA
        ws.merge_cells("A2:F2")

    filas_indicadores = _tabla_indicadores_bloque(direccion, bloque)
    t = bloque["tiempo_respuesta"]
    if t:
        filas_indicadores += [
            {"Indicador": "Tiempo de respuesta — media (ms)", "Valor": t["media_ms"]},
            {"Indicador": "Tiempo de respuesta — mediana (ms)", "Valor": t["mediana_ms"]},
            {"Indicador": "Tiempo de respuesta — desv. estándar (ms)", "Valor": t["desv_estandar_ms"]},
            {"Indicador": "Tiempo de respuesta — mínimo (ms)", "Valor": t["min_ms"]},
            {"Indicador": "Tiempo de respuesta — máximo (ms)", "Valor": t["max_ms"]},
        ]
    fila_siguiente = _escribir_tabla(
        ws, ["Indicador", "Valor"], filas_indicadores, fila_inicio=3, nombre_tabla=f"Indicadores{nombre_hoja.split()[1]}"
    )

    # --- gráfico: matriz de confusión (conteos) ---
    conteos = bloque["conteos"]
    fila_grafico = fila_siguiente
    ws.cell(row=fila_grafico, column=1, value="Categoría")
    ws.cell(row=fila_grafico, column=2, value="Conteo")
    etiquetas = [
        ("Aceptaciones correctas", conteos["aceptaciones_correctas"]),
        ("Falsos rechazos", conteos["falsos_rechazos"]),
        ("Rechazos correctos", conteos["rechazos_correctos"]),
        ("Falsas aceptaciones", conteos["falsas_aceptaciones"]),
    ]
    for i, (etiqueta, valor) in enumerate(etiquetas, start=1):
        ws.cell(row=fila_grafico + i, column=1, value=etiqueta)
        ws.cell(row=fila_grafico + i, column=2, value=valor)
    _grafico_barras(
        ws, "Matriz de confusión — global (conteos)", "N° de eventos",
        Reference(ws, min_col=2, min_row=fila_grafico, max_row=fila_grafico + len(etiquetas)),
        Reference(ws, min_col=1, min_row=fila_grafico + 1, max_row=fila_grafico + len(etiquetas)),
        f"D{fila_grafico}",
    )

    # --- tabla + gráfico: precisión por prenda ---
    fila_prenda_titulo = fila_grafico + len(etiquetas) + 3
    ws.cell(row=fila_prenda_titulo, column=1, value="Precisión por prenda").font = Font(bold=True)
    filas_prenda = []
    for p in PRENDAS:
        d = bloque["precision_por_prenda"][p]
        filas_prenda.append({
            "Prenda": p,
            "n": d["n_total"],
            "% precisión de detección": d["precision_deteccion_pct"],
            "% detecciones falsas": d["pct_detecciones_falsas"],
            "% detecciones perdidas": d["pct_detecciones_perdidas"],
        })
    encabezados_prenda = ["Prenda", "n", "% precisión de detección", "% detecciones falsas", "% detecciones perdidas"]
    fila_prenda_tabla = fila_prenda_titulo + 1
    fila_siguiente_prenda = _escribir_tabla(
        ws, encabezados_prenda, filas_prenda, fila_inicio=fila_prenda_tabla,
        nombre_tabla=f"PrecisionPrenda{nombre_hoja.split()[1]}"
    )
    _grafico_barras(
        ws, "% de precisión de detección por prenda", "%",
        Reference(ws, min_col=encabezados_prenda.index("% precisión de detección") + 1,
                  min_row=fila_prenda_tabla, max_row=fila_prenda_tabla + len(filas_prenda)),
        Reference(ws, min_col=1, min_row=fila_prenda_tabla + 1, max_row=fila_prenda_tabla + len(filas_prenda)),
        f"D{fila_prenda_tabla}",
    )

    # --- tabla + gráfico: por participante ---
    fila_part_titulo = fila_siguiente_prenda + 12  # deja espacio debajo del gráfico anterior
    ws.cell(row=fila_part_titulo, column=1, value="Por participante").font = Font(bold=True)
    filas_participante = []
    for participante, b in sorted(bloque["por_participante"].items()):
        vd = b["variable_dependiente"]
        filas_participante.append({
            "Participante": participante,
            "n": b["n_total"],
            "% precisión general": b["precision_general_pct"],
            "% aceptaciones correctas": b["aceptaciones_correctas_pct"],
            "% rechazos correctos": b["rechazos_correctos_pct"],
            "% cumplimiento protocolo (var. dep.)": vd["pct_cumplimiento_protocolo"],
            "N° incumplimientos (var. dep.)": vd["n_incumplimientos"],
        })
    encabezados_part = ["Participante", "n", "% precisión general", "% aceptaciones correctas",
                         "% rechazos correctos", "% cumplimiento protocolo (var. dep.)", "N° incumplimientos (var. dep.)"]
    fila_part_tabla = fila_part_titulo + 1
    fila_siguiente_part = _escribir_tabla(ws, encabezados_part, filas_participante, fila_inicio=fila_part_tabla,
                     nombre_tabla=f"PorParticipante{nombre_hoja.split()[1]}")
    if filas_participante:
        _grafico_barras(
            ws, "% precisión general por participante", "%",
            Reference(ws, min_col=encabezados_part.index("% precisión general") + 1,
                      min_row=fila_part_tabla, max_row=fila_part_tabla + len(filas_participante)),
            Reference(ws, min_col=1, min_row=fila_part_tabla + 1, max_row=fila_part_tabla + len(filas_participante)),
            f"J{fila_part_tabla}",
        )

    # --- tabla + gráfico: diagnóstico de detección YOLOv11 -- cantidad de
    # objetos detectados y confianza (%) por clase. Sección separada, con
    # su propio título de advertencia, distinta de "Precisión por prenda"
    # (esa compara contra la verdad fijada por el investigador; esta solo
    # reporta el score crudo del modelo).
    dobj = bloque.get("deteccion_objetos")
    if dobj and dobj.get("n_con_dato"):
        fila_diag_titulo = fila_siguiente_part + 12
        ws.cell(row=fila_diag_titulo, column=1,
                value="Diagnóstico de detección YOLOv11 (NO es un indicador oficial del plan)").font = Font(bold=True)
        ws.cell(row=fila_diag_titulo + 1, column=1, value=(
            "Cantidad de objetos (cajas) detectados y confianza del modelo (score YOLO, en %) por clase -- "
            "distinto de 'Precisión por prenda' arriba (esa mide si la decisión final fue correcta contra lo "
            "que se fijó como verdad)."
        )).font = _FUENTE_NOTA
        ws.merge_cells(start_row=fila_diag_titulo + 1, start_column=1, end_row=fila_diag_titulo + 1, end_column=6)

        filas_diag = []
        for p in PRENDAS:
            s = dobj["confianza_por_prenda"].get(p)
            filas_diag.append({
                "Prenda": p,
                "Veces detectada (con confianza)": s["n"] if s else 0,
                "Confianza promedio (%)": s["promedio_pct"] if s else "",
                "Confianza mínima (%)": s["min_pct"] if s else "",
                "Confianza máxima (%)": s["max_pct"] if s else "",
            })
        encabezados_diag = ["Prenda", "Veces detectada (con confianza)", "Confianza promedio (%)",
                             "Confianza mínima (%)", "Confianza máxima (%)"]
        fila_diag_tabla = fila_diag_titulo + 2
        fila_siguiente_diag = _escribir_tabla(
            ws, encabezados_diag, filas_diag, fila_inicio=fila_diag_tabla,
            nombre_tabla=f"DiagnosticoDeteccion{nombre_hoja.split()[1]}"
        )
        ws.cell(
            row=fila_siguiente_diag, column=1,
            value=f"Promedio de objetos detectados por evento: {dobj['promedio_objetos_detectados_por_evento']} (n={dobj['n_con_dato']})",
        ).font = _FUENTE_NOTA
        _grafico_barras(
            ws, "Confianza promedio de detección (%) por prenda", "%",
            Reference(ws, min_col=encabezados_diag.index("Confianza promedio (%)") + 1,
                      min_row=fila_diag_tabla, max_row=fila_diag_tabla + len(filas_diag)),
            Reference(ws, min_col=1, min_row=fila_diag_tabla + 1, max_row=fila_diag_tabla + len(filas_diag)),
            f"D{fila_diag_tabla}",
        )

    _autoajustar_columnas(ws)


# ---------- hoja: Control secuencial ----------
def _hoja_control_secuencial(wb, resumen_control):
    ws = wb.create_sheet("Control secuencial")
    ws["A1"] = "Control secuencial — acceso no autorizado (NO es Dimensión 2/3)"
    ws["A1"].font = _FUENTE_TITULO

    if not resumen_control.get("n_total"):
        ws["A3"] = "Todavía no hay eventos de control_no_autorizado registrados."
        _autoajustar_columnas(ws)
        return

    t = resumen_control.get("tiempo_respuesta") or {}
    filas = [
        {"Indicador": "n total de eventos", "Valor": resumen_control["n_total"]},
        {"Indicador": "N° bloqueados correctamente", "Valor": resumen_control["n_bloqueados_correctamente"]},
        {"Indicador": "N° de fallos de bloqueo", "Valor": resumen_control["n_fallos_de_bloqueo"]},
        {"Indicador": "% bloqueado correctamente", "Valor": resumen_control["pct_bloqueo_correcto"]},
    ]
    if t:
        filas += [
            {"Indicador": "Tiempo de respuesta — media (ms)", "Valor": t["media_ms"]},
            {"Indicador": "Tiempo de respuesta — mediana (ms)", "Valor": t["mediana_ms"]},
        ]
    _escribir_tabla(ws, ["Indicador", "Valor"], filas, fila_inicio=3, nombre_tabla="ControlSecuencial")
    _autoajustar_columnas(ws)


# ---------- hoja: Datos crudos ----------
def _hoja_datos_crudos(wb, filas_csv, campos_csv):
    ws = wb.create_sheet("Datos crudos")
    _escribir_tabla(ws, campos_csv, filas_csv, nombre_tabla="DatosCrudosEPP")
    _autoajustar_columnas(ws)
    ws.freeze_panes = "A2"


# ---------- función pública (ensambla todas las hojas) ----------
def generar_reporte(ruta_csv, ruta_salida=None):
    """Genera el reporte .xlsx a partir de ruta_csv (el CSV FORMAL de
    logger_csv_epp.py — nunca el de producción). Si no se indica
    ruta_salida, se escribe junto al CSV como
    'reporte_dimension2y3_AAAAMMDD_HHMMSS.xlsx'. Devuelve la ruta final."""
    resumen = calcular_indicadores(ruta_csv)
    resumen_control = calcular_control_secuencial(ruta_csv)

    with open(ruta_csv, "r", encoding="utf-8") as f:
        lector = csv.DictReader(f)
        campos_csv = lector.fieldnames
        filas_csv = list(lector)

    wb = Workbook()
    wb.remove(wb.active)

    if resumen["dimension2_ingreso"]:
        _hoja_dimension(wb, "Dimensión 2 (Ingreso)", "ingreso", resumen["dimension2_ingreso"])
    if resumen["dimension3_egreso"]:
        _hoja_dimension(wb, "Dimensión 3 (Egreso)", "egreso", resumen["dimension3_egreso"])
    _hoja_control_secuencial(wb, resumen_control)
    _hoja_datos_crudos(wb, filas_csv, campos_csv)

    if ruta_salida is None:
        marca_tiempo = datetime.now().strftime("%Y%m%d_%H%M%S")
        carpeta = os.path.dirname(os.path.abspath(ruta_csv))
        ruta_salida = os.path.join(carpeta, f"reporte_dimension2y3_{marca_tiempo}.xlsx")

    wb.save(ruta_salida)
    return ruta_salida


# ---------- punto de entrada ----------
if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python generar_reporte_excel_epp.py <ruta_al_csv>")
        sys.exit(1)
    ruta = generar_reporte(sys.argv[1])
    print(f"Reporte generado: {ruta}")
