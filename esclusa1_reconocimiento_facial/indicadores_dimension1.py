"""Cálculo de los indicadores de la Dimensión 1 (esclusa 1) desde
ficha_registro_esclusa1.csv, para las dos variables de la Matriz de
Consistencia del plan de tesis:

  - Variable independiente (reconocimiento facial): % precisión, %
    aceptaciones correctas, % rechazos/falsos rechazos.
  - Variable dependiente (cumplimiento del protocolo de ingreso): % de
    ingresos que cumplen el protocolo, N° de incumplimientos.

`variable_dependiente.pct_cumplimiento_protocolo_ingreso` = `precision_general_pct`
(mismo cálculo). `n_incumplimientos_ingreso` = `falsos_rechazos + falsas_aceptaciones`.

Indicadores:
  - precision_general:          % de eventos con decisión correcta (aceptar
                                 autorizado o rechazar no autorizado).
  - aceptaciones_correctas_pct: % de eventos de un AUTORIZADO aceptados.
  - falsos_rechazos_pct:        % de eventos de un AUTORIZADO rechazados.
  - rechazos_correctos_pct:     % de eventos de un NO AUTORIZADO rechazados.
  - falsas_aceptaciones_pct:    % de eventos de un NO AUTORIZADO aceptados.

Los indicadores formales se calculan solo sobre `medio_presentacion ==
"en_vivo"` (los eventos "foto_pantalla" son del módulo exploratorio de
liveness). Filas sin esa columna se tratan como "en_vivo". El número de
filas excluidas queda en `resumen["n_filas_excluidas_foto_pantalla"]`.

Uso como script:
    python indicadores_dimension1.py logs/ficha_registro_esclusa1.csv

Uso como módulo:
    from indicadores_dimension1 import calcular_indicadores
    resumen = calcular_indicadores("logs/ficha_registro_esclusa1.csv")
"""

import csv
import statistics
import sys
from collections import defaultdict


# ---------- lectura del CSV y utilidades ----------
def _to_bool(valor):
    """Convierte texto a bool."""
    return str(valor).strip().lower() in ("true", "1", "verdadero", "si", "sí")


def _leer_filas(ruta_csv):
    """Carga las filas del CSV."""
    with open(ruta_csv, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _tiempos_respuesta(filas):
    """Estadísticos del tiempo de respuesta."""
    valores = [float(f["tiempo_respuesta_ms"]) for f in filas if f.get("tiempo_respuesta_ms")]
    if not valores:
        return None
    return {
        "n": len(valores),
        "media_ms": round(statistics.mean(valores), 2),
        "mediana_ms": round(statistics.median(valores), 2),
        "desv_estandar_ms": round(statistics.pstdev(valores), 2) if len(valores) > 1 else 0.0,
        "min_ms": round(min(valores), 2),
        "max_ms": round(max(valores), 2),
    }


# ---------- cálculo de indicadores ----------
def _bloque_confusion(filas):
    """Calcula el desglose de la matriz de confusión para un subconjunto de filas."""
    autorizados = [f for f in filas if _to_bool(f["es_autorizado"])]
    no_autorizados = [f for f in filas if not _to_bool(f["es_autorizado"])]

    aceptados_correctos = [f for f in autorizados if f["resultado_sistema"] == "aceptado"]
    falsos_rechazos = [f for f in autorizados if f["resultado_sistema"] == "rechazado"]
    rechazos_correctos = [f for f in no_autorizados if f["resultado_sistema"] == "rechazado"]
    falsas_aceptaciones = [f for f in no_autorizados if f["resultado_sistema"] == "aceptado"]

    total = len(filas)
    aciertos = len(aceptados_correctos) + len(rechazos_correctos)
    incumplimientos = len(falsos_rechazos) + len(falsas_aceptaciones)

    def pct(n, d):
        return round(100 * n / d, 2) if d else None

    return {
        "n_total": total,
        "n_autorizados": len(autorizados),
        "n_no_autorizados": len(no_autorizados),
        "precision_general_pct": pct(aciertos, total),
        "aceptaciones_correctas_pct": pct(len(aceptados_correctos), len(autorizados)),
        "falsos_rechazos_pct": pct(len(falsos_rechazos), len(autorizados)),
        "rechazos_correctos_pct": pct(len(rechazos_correctos), len(no_autorizados)),
        "falsas_aceptaciones_pct": pct(len(falsas_aceptaciones), len(no_autorizados)),
        "conteos": {
            "aceptaciones_correctas": len(aceptados_correctos),
            "falsos_rechazos": len(falsos_rechazos),
            "rechazos_correctos": len(rechazos_correctos),
            "falsas_aceptaciones": len(falsas_aceptaciones),
        },
        # Variable dependiente: cumplimiento del protocolo de ingreso.
        "variable_dependiente": {
            "pct_cumplimiento_protocolo_ingreso": pct(aciertos, total),
            "n_incumplimientos_ingreso": incumplimientos,
        },
    }


# ---------- función pública ----------
def calcular_indicadores(ruta_csv):
    """Resumen global y desglose por condición (iluminación x distancia) y por
    participante. Excluye intentos con medio_presentacion='foto_pantalla'."""
    filas_todas = _leer_filas(ruta_csv)
    if not filas_todas:
        raise ValueError(f"{ruta_csv} no tiene filas registradas todavía.")

    filas = [f for f in filas_todas if f.get("medio_presentacion", "en_vivo") != "foto_pantalla"]
    n_excluidas_foto = len(filas_todas) - len(filas)
    if not filas:
        raise ValueError(
            f"{ruta_csv} solo tiene intentos con medio_presentacion='foto_pantalla' "
            "(módulo exploratorio de liveness, fuera del plan aprobado) — no hay ningún "
            "evento 'en_vivo' para calcular los indicadores formales de la Dimensión 1."
        )

    resumen = {
        "archivo": ruta_csv,
        "n_filas_excluidas_foto_pantalla": n_excluidas_foto,
        "global": _bloque_confusion(filas),
        "tiempo_respuesta": _tiempos_respuesta(filas),
        "por_condicion": {},
        "por_participante": {},
        "condiciones_incompletas": False,
    }

    filas_con_condicion = [
        f for f in filas if f.get("condicion_iluminacion") and f.get("condicion_distancia")
    ]
    if len(filas_con_condicion) < len(filas):
        resumen["condiciones_incompletas"] = True

    grupos_condicion = defaultdict(list)
    for f in filas_con_condicion:
        clave = (f["condicion_iluminacion"], f["condicion_distancia"])
        grupos_condicion[clave].append(f)
    for (iluminacion, distancia), grupo in grupos_condicion.items():
        resumen["por_condicion"][f"{iluminacion} / {distancia}"] = {
            **_bloque_confusion(grupo),
            "tiempo_respuesta": _tiempos_respuesta(grupo),
        }

    grupos_participante = defaultdict(list)
    for f in filas:
        grupos_participante[f["participante_id"]].append(f)
    for participante_id, grupo in grupos_participante.items():
        resumen["por_participante"][participante_id] = {
            **_bloque_confusion(grupo),
            "tiempo_respuesta": _tiempos_respuesta(grupo),
        }

    return resumen


# ---------- impresión en consola ----------
def _imprimir_bloque(titulo, bloque):
    """Imprime los indicadores de un bloque."""
    print(f"\n{titulo}")
    print(f"  n = {bloque['n_total']}  (autorizados: {bloque['n_autorizados']}, no autorizados: {bloque['n_no_autorizados']})")
    print("  -- Variable independiente (Sistema de reconocimiento facial) --")
    print(f"  % precisión general:        {bloque['precision_general_pct']}")
    print(f"  % aceptaciones correctas:   {bloque['aceptaciones_correctas_pct']}  ({bloque['conteos']['aceptaciones_correctas']}/{bloque['n_autorizados']})")
    print(f"  % falsos rechazos:          {bloque['falsos_rechazos_pct']}  ({bloque['conteos']['falsos_rechazos']}/{bloque['n_autorizados']})")
    print(f"  % rechazos correctos:       {bloque['rechazos_correctos_pct']}  ({bloque['conteos']['rechazos_correctos']}/{bloque['n_no_autorizados']})")
    print(f"  % falsas aceptaciones:      {bloque['falsas_aceptaciones_pct']}  ({bloque['conteos']['falsas_aceptaciones']}/{bloque['n_no_autorizados']})")
    vd = bloque["variable_dependiente"]
    print("  -- Variable dependiente (Cumplimiento del protocolo de ingreso) --")
    print(f"  % de ingresos que cumplen el protocolo:  {vd['pct_cumplimiento_protocolo_ingreso']}")
    print(f"  N° de incumplimientos detectados:        {vd['n_incumplimientos_ingreso']}")


def imprimir_resumen(resumen):
    """Imprime el reporte completo."""
    print(f"=== Indicadores Dimensión 1 — {resumen['archivo']} ===")
    if resumen.get("n_filas_excluidas_foto_pantalla"):
        print(
            f"AVISO: se excluyeron {resumen['n_filas_excluidas_foto_pantalla']} fila(s) con "
            "medio_presentacion='foto_pantalla' (módulo exploratorio de liveness, fuera del "
            "plan aprobado) de TODOS los cálculos de abajo."
        )
    _imprimir_bloque("GLOBAL", resumen["global"])

    t = resumen["tiempo_respuesta"]
    if t:
        print(f"\nTiempo de respuesta: media {t['media_ms']} ms, mediana {t['mediana_ms']} ms, "
              f"desv. estándar {t['desv_estandar_ms']} ms, rango [{t['min_ms']}, {t['max_ms']}] (n={t['n']})")

    if resumen["condiciones_incompletas"]:
        print("\nAVISO: no todas las filas tienen condicion_iluminacion/condicion_distancia "
              "llenadas — esto es normal en una ronda piloto de calibración, pero para la "
              "medición formal de Fase 3 (los 60 eventos del diseño muestral) esas columnas "
              "deben estar completas para poder desglosar por condición.")

    if resumen["por_condicion"]:
        print("\n--- Desglose por condición (iluminación / distancia) ---")
        for clave, bloque in sorted(resumen["por_condicion"].items()):
            _imprimir_bloque(clave, bloque)

    print("\n--- Desglose por participante ---")
    for participante_id, bloque in sorted(resumen["por_participante"].items()):
        _imprimir_bloque(participante_id, bloque)


# ---------- punto de entrada ----------
if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python indicadores_dimension1.py <ruta_al_csv>")
        sys.exit(1)
    imprimir_resumen(calcular_indicadores(sys.argv[1]))
