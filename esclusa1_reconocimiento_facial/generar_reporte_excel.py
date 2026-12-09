"""Generación automática del reporte en Excel — Dimensión 1 (reconocimiento facial).

Lee logs/ficha_registro_esclusa1.csv y escribe un .xlsx con varias hojas,
reusando los cálculos de indicadores_dimension1.py.

Hojas:
  1. Datos crudos        — todas las columnas del CSV.
  2. Indicadores Globales — % precisión, % aceptaciones correctas, %
                             falsos rechazos, tiempo de respuesta, y
                             gráfico de la matriz de confusión.
  3. Por Condición        — desglose por iluminación x distancia, con
                             gráficos de % aceptaciones correctas y
                             tiempo de respuesta.
  4. Por Participante     — desglose por participante.
  5. Diagnóstico (extra)  — tiempo de respuesta por evento (vista
                             exploratoria, no es un indicador del plan).

Uso como script:
    python generar_reporte_excel.py logs/ficha_registro_esclusa1.csv

Uso como función (lo usa el botón "Generar reporte Excel" de reconocimiento.py):
    from generar_reporte_excel import generar_reporte
    ruta_salida = generar_reporte("logs/ficha_registro_esclusa1.csv")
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

from indicadores_dimension1 import calcular_indicadores

# ---------- estilos ----------
_RELLENO_ENCABEZADO = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_FUENTE_ENCABEZADO = Font(color="FFFFFF", bold=True)
_FUENTE_TITULO = Font(bold=True, size=13)
_FUENTE_NOTA = Font(italic=True, size=9, color="808080")


# ---------- utilidades de escritura en Excel ----------
def _autoajustar_columnas(ws, ancho_min=10, ancho_max=45):
    """Ajusta el ancho de columnas."""
    for columna in ws.columns:
        letra = get_column_letter(columna[0].column)
        largo = max((len(str(c.value)) for c in columna if c.value is not None), default=0)
        ws.column_dimensions[letra].width = max(ancho_min, min(ancho_max, largo + 2))


def _escribir_tabla(ws, encabezados, filas, fila_inicio=1, nombre_tabla=None):
    """Escribe encabezados+filas como Tabla nativa de Excel. Devuelve la fila siguiente."""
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
        rango = (
            f"{get_column_letter(1)}{fila_inicio}:"
            f"{get_column_letter(len(encabezados))}{fila_fin}"
        )
        tabla = Table(displayName=nombre_tabla, ref=rango)
        tabla.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2", showRowStripes=True, showFirstColumn=False
        )
        ws.add_table(tabla)

    return fila_fin + 2  # deja una fila en blanco antes de lo siguiente


# ---------- hoja: Datos crudos ----------
def _hoja_datos_crudos(wb, filas_csv, campos_csv):
    """Crea la hoja de datos crudos."""
    ws = wb.create_sheet("Datos crudos")
    _escribir_tabla(ws, campos_csv, filas_csv, nombre_tabla="DatosCrudos")
    _autoajustar_columnas(ws)
    ws.freeze_panes = "A2"


# ---------- hoja: Indicadores Globales ----------
def _tabla_indicadores_bloque(bloque):
    """Convierte un bloque de _bloque_confusion() en filas legibles para Excel."""
    vd = bloque["variable_dependiente"]
    return [
        {"Indicador": "n total de eventos", "Valor": bloque["n_total"]},
        {"Indicador": "n autorizados / no autorizados",
         "Valor": f"{bloque['n_autorizados']} / {bloque['n_no_autorizados']}"},
        {"Indicador": "— Variable independiente: Sistema de reconocimiento facial —", "Valor": ""},
        {"Indicador": "% precisión general (plan)", "Valor": bloque["precision_general_pct"]},
        {"Indicador": "% aceptaciones correctas (plan)", "Valor": bloque["aceptaciones_correctas_pct"]},
        {"Indicador": "% falsos rechazos (plan)", "Valor": bloque["falsos_rechazos_pct"]},
        {"Indicador": "% rechazos correctos (complementario)", "Valor": bloque["rechazos_correctos_pct"]},
        {"Indicador": "% falsas aceptaciones (complementario)", "Valor": bloque["falsas_aceptaciones_pct"]},
        {"Indicador": "conteo: aceptaciones correctas", "Valor": bloque["conteos"]["aceptaciones_correctas"]},
        {"Indicador": "conteo: falsos rechazos", "Valor": bloque["conteos"]["falsos_rechazos"]},
        {"Indicador": "conteo: rechazos correctos", "Valor": bloque["conteos"]["rechazos_correctos"]},
        {"Indicador": "conteo: falsas aceptaciones", "Valor": bloque["conteos"]["falsas_aceptaciones"]},
        {"Indicador": "— Variable dependiente: Cumplimiento del protocolo de ingreso —", "Valor": ""},
        {"Indicador": "% de ingresos que cumplen el protocolo (plan)",
         "Valor": vd["pct_cumplimiento_protocolo_ingreso"]},
        {"Indicador": "N° de incumplimientos detectados en el ingreso (plan)",
         "Valor": vd["n_incumplimientos_ingreso"]},
    ]


def _hoja_indicadores_globales(wb, resumen):
    """Crea la hoja de indicadores globales."""
    ws = wb.create_sheet("Indicadores Globales")
    ws["A1"] = "Indicadores Dimensión 1 — Reconocimiento facial (GLOBAL, todos los eventos 'en_vivo')"
    ws["A1"].font = _FUENTE_TITULO

    if resumen.get("n_filas_excluidas_foto_pantalla"):
        ws["A2"] = (
            f"AVISO: se excluyeron {resumen['n_filas_excluidas_foto_pantalla']} fila(s) con "
            "medio_presentacion='foto_pantalla' (módulo exploratorio de liveness, fuera del plan "
            "aprobado) de TODOS los indicadores de este reporte."
        )
        ws["A2"].font = _FUENTE_NOTA
        ws.merge_cells("A2:F2")

    filas = _tabla_indicadores_bloque(resumen["global"])
    t = resumen["tiempo_respuesta"]
    if t:
        filas += [
            {"Indicador": "Tiempo de respuesta — media (ms)", "Valor": t["media_ms"]},
            {"Indicador": "Tiempo de respuesta — mediana (ms)", "Valor": t["mediana_ms"]},
            {"Indicador": "Tiempo de respuesta — desv. estándar (ms)", "Valor": t["desv_estandar_ms"]},
            {"Indicador": "Tiempo de respuesta — mínimo (ms)", "Valor": t["min_ms"]},
            {"Indicador": "Tiempo de respuesta — máximo (ms)", "Valor": t["max_ms"]},
        ]

    fila_siguiente = _escribir_tabla(ws, ["Indicador", "Valor"], filas, fila_inicio=3, nombre_tabla="IndicadoresGlobales")

    # --- gráfico: matriz de confusión (conteos) ---
    conteos = resumen["global"]["conteos"]
    fila_grafico_datos = fila_siguiente
    ws.cell(row=fila_grafico_datos, column=1, value="Categoría")
    ws.cell(row=fila_grafico_datos, column=2, value="Conteo")
    etiquetas = [
        ("Aceptaciones correctas", conteos["aceptaciones_correctas"]),
        ("Falsos rechazos", conteos["falsos_rechazos"]),
        ("Rechazos correctos", conteos["rechazos_correctos"]),
        ("Falsas aceptaciones", conteos["falsas_aceptaciones"]),
    ]
    for i, (etiqueta, valor) in enumerate(etiquetas, start=1):
        ws.cell(row=fila_grafico_datos + i, column=1, value=etiqueta)
        ws.cell(row=fila_grafico_datos + i, column=2, value=valor)

    grafico = BarChart()
    grafico.type = "col"
    grafico.title = "Matriz de confusión — global (conteos)"
    grafico.y_axis.title = "N° de eventos"
    datos = Reference(ws, min_col=2, min_row=fila_grafico_datos, max_row=fila_grafico_datos + len(etiquetas))
    categorias = Reference(ws, min_col=1, min_row=fila_grafico_datos + 1, max_row=fila_grafico_datos + len(etiquetas))
    grafico.add_data(datos, titles_from_data=True)
    grafico.set_categories(categorias)
    grafico.legend = None
    ws.add_chart(grafico, f"D{fila_grafico_datos}")

    _autoajustar_columnas(ws)


# ---------- hoja: Por Condición ----------
def _hoja_por_condicion(wb, resumen):
    """Crea la hoja por condición."""
    ws = wb.create_sheet("Por Condición")
    ws["A1"] = "Indicadores Dimensión 1 — desglose por condición (iluminación × distancia)"
    ws["A1"].font = _FUENTE_TITULO

    if resumen["condiciones_incompletas"]:
        ws["A2"] = (
            "AVISO: no todas las filas del CSV tienen iluminación/distancia llenadas "
            "(normal en una ronda de calibración; para la medición formal de Fase 3 deben "
            "estar completas en los 60 eventos de la Dimensión 1)."
        )
        ws["A2"].font = _FUENTE_NOTA

    filas = []
    for clave, bloque in sorted(resumen["por_condicion"].items()):
        t = bloque.get("tiempo_respuesta") or {}
        vd = bloque["variable_dependiente"]
        filas.append({
            "Condición": clave,
            "n": bloque["n_total"],
            "% precisión general": bloque["precision_general_pct"],
            "% aceptaciones correctas": bloque["aceptaciones_correctas_pct"],
            "% falsos rechazos": bloque["falsos_rechazos_pct"],
            "Tiempo de respuesta medio (ms)": t.get("media_ms", ""),
            "% cumplimiento protocolo (var. dep.)": vd["pct_cumplimiento_protocolo_ingreso"],
            "N° incumplimientos (var. dep.)": vd["n_incumplimientos_ingreso"],
        })

    encabezados = ["Condición", "n", "% precisión general", "% aceptaciones correctas",
                   "% falsos rechazos", "Tiempo de respuesta medio (ms)",
                   "% cumplimiento protocolo (var. dep.)", "N° incumplimientos (var. dep.)"]
    fila_siguiente = _escribir_tabla(ws, encabezados, filas, fila_inicio=4, nombre_tabla="PorCondicion")

    if not filas:
        ws.cell(row=fila_siguiente, column=1,
                value="Todavía no hay suficientes datos con iluminación/distancia completas para graficar.")
        _autoajustar_columnas(ws)
        return

    # Tablas auxiliares + gráficos: por iluminación, por distancia, tiempo de respuesta.
    # Se grafica % precisión general y % falsas aceptaciones (no % aceptaciones
    # correctas, que no varía con iluminación/distancia en este diseño muestral).
    def _promedio_por_eje(indice_etiqueta):
        """Agrupa por un solo eje (iluminación o distancia)."""
        grupos = {}
        for clave, bloque in resumen["por_condicion"].items():
            etiqueta_eje = clave.split(" / ")[indice_etiqueta]
            grupos.setdefault(etiqueta_eje, []).append(bloque)
        filas_eje = []
        for etiqueta_eje, bloques in sorted(grupos.items()):
            n_total = sum(b["n_total"] for b in bloques)
            n_no_autorizados = sum(b["n_no_autorizados"] for b in bloques)
            aceptaciones_correctas = sum(b["conteos"]["aceptaciones_correctas"] for b in bloques)
            rechazos_correctos = sum(b["conteos"]["rechazos_correctos"] for b in bloques)
            falsas_aceptaciones = sum(b["conteos"]["falsas_aceptaciones"] for b in bloques)
            filas_eje.append({
                "etiqueta": etiqueta_eje,
                "pct_precision_general": (
                    round(100 * (aceptaciones_correctas + rechazos_correctos) / n_total, 2) if n_total else None
                ),
                "pct_falsas_aceptaciones": (
                    round(100 * falsas_aceptaciones / n_no_autorizados, 2) if n_no_autorizados else None
                ),
            })
        return filas_eje

    fila_cursor = fila_siguiente

    for titulo_eje, indice_eje, celda_grafico in [
        ("% precisión general y % falsas aceptaciones por ILUMINACIÓN", 0, "J4"),
        ("% precisión general y % falsas aceptaciones por DISTANCIA", 1, "J20"),
    ]:
        datos_eje = [f for f in _promedio_por_eje(indice_eje) if f["pct_precision_general"] is not None]
        if not datos_eje:
            continue
        ws.cell(row=fila_cursor, column=1, value=titulo_eje).font = Font(bold=True)
        fila_cursor += 1
        fila_datos_inicio = fila_cursor
        ws.cell(row=fila_cursor, column=1, value="Condición")
        ws.cell(row=fila_cursor, column=2, value="% precisión general")
        ws.cell(row=fila_cursor, column=3, value="% falsas aceptaciones")
        for d in datos_eje:
            fila_cursor += 1
            ws.cell(row=fila_cursor, column=1, value=d["etiqueta"])
            ws.cell(row=fila_cursor, column=2, value=d["pct_precision_general"])
            ws.cell(row=fila_cursor, column=3, value=d["pct_falsas_aceptaciones"])

        grafico = BarChart()
        grafico.type = "col"
        grafico.title = titulo_eje
        grafico.y_axis.title = "%"
        datos_ref = Reference(ws, min_col=2, max_col=3, min_row=fila_datos_inicio, max_row=fila_cursor)
        cat_ref = Reference(ws, min_col=1, min_row=fila_datos_inicio + 1, max_row=fila_cursor)
        grafico.add_data(datos_ref, titles_from_data=True)
        grafico.set_categories(cat_ref)
        grafico.legend.position = "b"
        ws.add_chart(grafico, celda_grafico)
        fila_cursor += 3

    # gráfico de tiempo de respuesta medio por las 4 condiciones (ya está en la tabla principal)
    letra_col_tiempo = get_column_letter(encabezados.index("Tiempo de respuesta medio (ms)") + 1)
    grafico_tiempo = BarChart()
    grafico_tiempo.type = "col"
    grafico_tiempo.title = "Tiempo de respuesta medio por condición (ms)"
    grafico_tiempo.y_axis.title = "ms"
    fila_datos_fin = 4 + len(filas)
    datos_ref = Reference(ws, min_col=encabezados.index("Tiempo de respuesta medio (ms)") + 1,
                           min_row=4, max_row=fila_datos_fin)
    cat_ref = Reference(ws, min_col=1, min_row=5, max_row=fila_datos_fin)
    grafico_tiempo.add_data(datos_ref, titles_from_data=True)
    grafico_tiempo.set_categories(cat_ref)
    grafico_tiempo.legend = None
    ws.add_chart(grafico_tiempo, "J36")

    _autoajustar_columnas(ws)


# ---------- hoja: Por Participante ----------
def _hoja_por_participante(wb, resumen):
    """Crea la hoja por participante."""
    ws = wb.create_sheet("Por Participante")
    ws["A1"] = "Indicadores Dimensión 1 — desglose por participante"
    ws["A1"].font = _FUENTE_TITULO

    filas = []
    for participante_id, bloque in sorted(resumen["por_participante"].items()):
        vd = bloque["variable_dependiente"]
        filas.append({
            "Participante": participante_id,
            "n": bloque["n_total"],
            "% precisión general": bloque["precision_general_pct"],
            "% aceptaciones correctas": bloque["aceptaciones_correctas_pct"],
            "% falsos rechazos": bloque["falsos_rechazos_pct"],
            "% rechazos correctos": bloque["rechazos_correctos_pct"],
            "% cumplimiento protocolo (var. dep.)": vd["pct_cumplimiento_protocolo_ingreso"],
            "N° incumplimientos (var. dep.)": vd["n_incumplimientos_ingreso"],
        })
    encabezados = ["Participante", "n", "% precisión general", "% aceptaciones correctas",
                   "% falsos rechazos", "% rechazos correctos",
                   "% cumplimiento protocolo (var. dep.)", "N° incumplimientos (var. dep.)"]
    fila_siguiente = _escribir_tabla(ws, encabezados, filas, fila_inicio=3, nombre_tabla="PorParticipante")

    if filas:
        grafico = BarChart()
        grafico.type = "col"
        grafico.title = "% precisión general por participante"
        grafico.y_axis.title = "%"
        fila_datos_fin = 3 + len(filas)
        datos_ref = Reference(ws, min_col=encabezados.index("% precisión general") + 1, min_row=3, max_row=fila_datos_fin)
        cat_ref = Reference(ws, min_col=1, min_row=4, max_row=fila_datos_fin)
        grafico.add_data(datos_ref, titles_from_data=True)
        grafico.set_categories(cat_ref)
        grafico.legend = None
        ws.add_chart(grafico, "J3")

    _autoajustar_columnas(ws)


# ---------- hoja: Diagnóstico (extra) ----------
def _hoja_diagnostico_extra(wb, filas_csv):
    """Hoja exploratoria de tiempo de respuesta (no es un indicador del plan)."""
    ws = wb.create_sheet("Diagnóstico (extra)")
    ws["A1"] = "Tiempo de respuesta por evento (vista exploratoria, no es un indicador del plan)"
    ws["A1"].font = _FUENTE_TITULO
    ws["A2"] = "Muestra si el sistema se hizo más lento/rápido durante la sesión."
    ws["A2"].font = _FUENTE_NOTA
    ws["A2"].alignment = Alignment(wrap_text=True)
    ws.merge_cells("A2:F2")

    filas = [
        {"evento_id": f["evento_id"], "tiempo_respuesta_ms": f["tiempo_respuesta_ms"]}
        for f in filas_csv if f.get("tiempo_respuesta_ms")
    ]
    fila_siguiente = _escribir_tabla(
        ws, ["evento_id", "tiempo_respuesta_ms"], filas, fila_inicio=4, nombre_tabla="DiagnosticoTiempos"
    )

    if filas:
        grafico = BarChart()
        grafico.type = "col"
        grafico.title = "Tiempo de respuesta por evento (orden cronológico) — exploratorio"
        grafico.y_axis.title = "ms"
        grafico.x_axis.title = "evento_id"
        fila_datos_fin = 4 + len(filas)
        datos_ref = Reference(ws, min_col=2, min_row=4, max_row=fila_datos_fin)
        cat_ref = Reference(ws, min_col=1, min_row=5, max_row=fila_datos_fin)
        grafico.add_data(datos_ref, titles_from_data=True)
        grafico.set_categories(cat_ref)
        grafico.legend = None
        grafico.width = 24
        ws.add_chart(grafico, "D4")

    _autoajustar_columnas(ws)


# ---------- función pública (ensambla todas las hojas) ----------
def generar_reporte(ruta_csv, ruta_salida=None):
    """Genera el reporte .xlsx a partir de ruta_csv. Si no se indica
    ruta_salida, se escribe junto al CSV como
    'reporte_dimension1_AAAAMMDD_HHMMSS.xlsx'. Devuelve la ruta final."""
    resumen = calcular_indicadores(ruta_csv)

    with open(ruta_csv, "r", encoding="utf-8") as f:
        lector = csv.DictReader(f)
        campos_csv = lector.fieldnames
        filas_csv = list(lector)

    wb = Workbook()
    wb.remove(wb.active)  # la hoja "Sheet" por defecto, no la necesitamos

    _hoja_indicadores_globales(wb, resumen)
    _hoja_por_condicion(wb, resumen)
    _hoja_por_participante(wb, resumen)
    _hoja_datos_crudos(wb, filas_csv, campos_csv)
    _hoja_diagnostico_extra(wb, filas_csv)

    if ruta_salida is None:
        marca_tiempo = datetime.now().strftime("%Y%m%d_%H%M%S")
        carpeta = os.path.dirname(os.path.abspath(ruta_csv))
        ruta_salida = os.path.join(carpeta, f"reporte_dimension1_{marca_tiempo}.xlsx")

    wb.save(ruta_salida)
    return ruta_salida


# ---------- punto de entrada ----------
if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python generar_reporte_excel.py <ruta_al_csv>")
        sys.exit(1)
    ruta = generar_reporte(sys.argv[1])
    print(f"Reporte generado: {ruta}")
