"""Cálculo de los indicadores de las Dimensiones 2 y 3 (esclusa 2 — colocación
y retiro de EPP) directamente desde ficha_registro_esclusa2.csv (formal, nunca
desde eventos_produccion_esclusa2.csv).

Mismo criterio que indicadores_dimension1.py (esclusa 1): calcula el desglose
completo de la matriz de confusión para ambas variables de la Matriz de
Consistencia — ver "Nota de interpretación" abajo.

  - Variable independiente, Dimensión 2 (colocación de EPP, esclusa="ingreso"):
    "% de precisión de detección de los 3 EPP (mascarilla, bata, guantes),
    % de cumplimiento respecto a los 3 EPP exigidos, % de detecciones falsas,
    tiempo de respuesta."
  - Variable independiente, Dimensión 3 (retiro de EPP, esclusa="egreso"):
    "% de precisión en verificación de retiro, % de verificaciones correctas,
    % de errores de verificación, tiempo de respuesta."
  - Variable dependiente (Cumplimiento del protocolo, ambas esclusas):
    "% de ingresos/egresos que cumplen el protocolo y número de
    incumplimientos detectados, por cada esclusa."

Nota de interpretación:

  Ground truth = la columna "escenario" que el investigador fijó a propósito
  (no es una decisión del sistema) — no la columna "resultado" (esa es lo que
  el sistema decidió). "escenario" puede ser:
    - "completo":              en ingreso, las 3 prendas puestas; en egreso,
                                las 3 prendas realmente retiradas.
    - "incompleto_mascarilla"/ exactamente una prenda es la anómala: en
      "incompleto_bata"/        ingreso, esa prenda no estaba puesta; en
      "incompleto_guantes":     egreso, esa prenda no se había retirado
                                (las otras 2 sí cumplen la condición normal).
    - "incompleto" (legacy,     escenario "incompleto" sin especificar la
      sin prenda):              prenda, o un uso manual fuera de la interfaz.
                                Se puede usar para el cumplimiento global,
                                pero no se puede atribuir a una prenda — se
                                cuenta por separado en
                                resumen["n_incompleto_sin_prenda_legacy"].
    - "control_no_autorizado":  no es colocación/retiro de EPP — se resume
                                aparte (ver calcular_control_secuencial), no
                                entra en los indicadores de Dimensión 2/3.

  "cumple" (variable dependiente) = (escenario == "completo" y resultado ==
  "aceptado") o (escenario.startswith("incompleto") y resultado ==
  "rechazado") — es decir, el sistema tomó la decisión correcta para ese
  escenario. "incumplimiento" es lo contrario.

  Precisión por prenda (mascarilla/bata/guantes) se calcula aparte, comparando
  lo que el investigador fijó como verdad (según dirección+escenario, ver
  `_esperado_por_prenda`) contra lo que decidió el modelo para esa prenda (ver
  `_detectado_por_prenda`) — independiente de si el "resultado" global salió
  bien o mal; permite reportar, por ejemplo, "el modelo detecta mascarilla
  con 95% de precisión pero guantes solo con 80%".

  "Guantes" en ingreso usa una regla distinta de mascarilla/bata: el
  escenario "incompleto_guantes" en ingreso significa "un solo guante
  puesto" (no ausencia total, a diferencia de incompleto_mascarilla/bata).
  Por eso `_detectado_por_prenda()` usa num_guantes_detectados >= 2
  (completitud) para "guantes" en ingreso, y presencia simple para
  mascarilla/bata (ingreso y egreso) y para "guantes" en egreso (ahí basta
  que quede 1 guante puesto para considerar que no se retiró — ver
  validador_epp.py). Filas sin la columna num_guantes_detectados caen de
  vuelta a presencia simple automáticamente.

Solo usa filas con valido == True (excluye repeticiones descartadas desde la
interfaz, ver logger_csv_epp.py — columna 'valido'). El conteo de filas
excluidas por esto queda en resumen["n_filas_excluidas_invalidas"].

Uso como script:
    python indicadores_dimension2y3.py logs/ficha_registro_esclusa2.csv

Uso como módulo:
    from indicadores_dimension2y3 import calcular_indicadores, calcular_control_secuencial
    resumen = calcular_indicadores("logs/ficha_registro_esclusa2.csv")
    resumen_control = calcular_control_secuencial("logs/ficha_registro_esclusa2.csv")
"""

import csv
import statistics
import sys
from collections import defaultdict

PRENDAS = ("mascarilla", "bata", "guantes")
DIRECCIONES_EPP = ("ingreso", "egreso")

# Cuántas cajas de clase "guantes" se exigen para considerar "guantes"
# completo en ingreso al evaluar precisión por prenda. Constante propia (no
# importa config.py, porque este módulo también analiza CSVs fuera del
# entorno del proyecto) — debe coincidir con
# config.NUM_GUANTES_REQUERIDOS_INGRESO / validador_epp.py.
NUM_GUANTES_REQUERIDOS_INGRESO = 2


# ---------- lectura del CSV y utilidades ----------
def _to_bool(valor):
    return str(valor).strip().lower() in ("true", "1", "verdadero", "si", "sí")


def _leer_filas(ruta_csv):
    """Detecta filas mal formadas (menos columnas de las esperadas) antes de
    calcular nada, en vez de dejar que csv.DictReader las rellene con None en
    silencio."""
    with open(ruta_csv, "r", encoding="utf-8") as f:
        lector = csv.DictReader(f)
        filas = []
        filas_mal_formadas = []
        for numero_linea, fila in enumerate(lector, start=2):  # 1 es el encabezado
            if None in fila.values() or lector.restkey in fila:
                filas_mal_formadas.append(numero_linea)
                continue
            filas.append(fila)

    if filas_mal_formadas:
        lineas = ", ".join(str(n) for n in filas_mal_formadas)
        raise ValueError(
            f"{ruta_csv}: {len(filas_mal_formadas)} fila(s) mal formada(s) en las líneas "
            f"{lineas} -- tienen menos columnas de las esperadas, probablemente por un "
            "problema de comillas/comas al escribirlas. Antes de generar el reporte, "
            "corrige esas filas a mano en el CSV -- si se ignoran, esos eventos reales "
            "se pierden sin ningún aviso."
        )
    return filas


# ---------- cálculo de indicadores ----------
def _tiempos_respuesta(filas):
    """tiempo_respuesta_s en el CSV -> se reporta en ms, igual que Dimensión 1."""
    valores = [float(f["tiempo_respuesta_s"]) * 1000 for f in filas if f.get("tiempo_respuesta_s")]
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


def _esperado_por_prenda(direccion, escenario):
    """Devuelve {"mascarilla": bool, "bata": bool, "guantes": bool} -- lo que
    el investigador fijó como verdad para esa prenda en esa fila (si debería
    estar PUESTA/COMPLETA o no), según dirección + escenario. None si el
    escenario es "incompleto" legacy (no se puede atribuir a una prenda) o
    cualquier otro valor no reconocido.

    Para "guantes" en ingreso, True significa "deberían estar las DOS manos
    puestas" (completitud) -- ver _detectado_por_prenda, que compara esto
    contra num_guantes_detectados >= NUM_GUANTES_REQUERIDOS_INGRESO, no
    contra presencia simple."""
    si_cumple = direccion == "ingreso"  # ingreso completo: todo puesto (True); egreso completo: todo retirado (False)
    if escenario == "completo":
        return {p: si_cumple for p in PRENDAS}
    for p in PRENDAS:
        if escenario == f"incompleto_{p}":
            esperado = {q: si_cumple for q in PRENDAS}
            esperado[p] = not si_cumple
            return esperado
    return None  # "incompleto" legacy sin prenda, o valor desconocido


def _detectado_por_prenda(fila, prenda):
    """Qué decidió el modelo para esta prenda en esta fila, en los mismos
    términos que _esperado_por_prenda (presencia/completitud según
    corresponda):

      - mascarilla / bata: presencia simple (columna '<prenda>_detectada').
      - guantes en EGRESO: presencia simple también -- basta con que quede
        1 guante puesto para considerar que no se retiró correctamente
        (igual criterio que validador_epp.py).
      - guantes en INGRESO: completitud -- num_guantes_detectados >=
        NUM_GUANTES_REQUERIDOS_INGRESO (igual criterio que
        ResultadoValidacion.guantes_completo de validador_epp.py). Si la
        fila no tiene la columna num_guantes_detectados, cae de vuelta a
        presencia simple (esas filas no distinguen "un guante" de "los dos
        guantes")."""
    if prenda == "guantes" and fila.get("esclusa") == "ingreso":
        valor_bruto = str(fila.get("num_guantes_detectados", "")).strip()
        if valor_bruto != "":
            return int(valor_bruto) >= NUM_GUANTES_REQUERIDOS_INGRESO
        return _to_bool(fila.get("guantes_detectada"))
    return _to_bool(fila[f"{prenda}_detectada"])


def _bloque_confusion_global(filas):
    """Matriz de confusión sobre el cumplimiento GLOBAL (escenario completo/
    incompleto vs. resultado aceptado/rechazado) -- igual en espíritu al de
    Dimensión 1, pero la 'verdad' es la columna escenario, no es_autorizado.
    Usa directamente la columna 'resultado' (ya decidida por
    validador_epp.py con la regla de completitud de guantes aplicada) --
    no necesita _detectado_por_prenda aquí, eso es solo para el desglose por
    prenda de abajo."""
    completos = [f for f in filas if f["escenario"] == "completo"]
    incompletos = [f for f in filas if f["escenario"] != "completo"]

    aceptados_correctos = [f for f in completos if f["resultado"] == "aceptado"]
    falsos_rechazos = [f for f in completos if f["resultado"] == "rechazado"]
    rechazos_correctos = [f for f in incompletos if f["resultado"] == "rechazado"]
    falsas_aceptaciones = [f for f in incompletos if f["resultado"] == "aceptado"]

    total = len(filas)
    aciertos = len(aceptados_correctos) + len(rechazos_correctos)
    incumplimientos = len(falsos_rechazos) + len(falsas_aceptaciones)

    def pct(n, d):
        return round(100 * n / d, 2) if d else None

    return {
        "n_total": total,
        "n_completo": len(completos),
        "n_incompleto": len(incompletos),
        "precision_general_pct": pct(aciertos, total),
        "aceptaciones_correctas_pct": pct(len(aceptados_correctos), len(completos)),
        "falsos_rechazos_pct": pct(len(falsos_rechazos), len(completos)),
        "rechazos_correctos_pct": pct(len(rechazos_correctos), len(incompletos)),
        "falsas_aceptaciones_pct": pct(len(falsas_aceptaciones), len(incompletos)),
        "conteos": {
            "aceptaciones_correctas": len(aceptados_correctos),
            "falsos_rechazos": len(falsos_rechazos),
            "rechazos_correctos": len(rechazos_correctos),
            "falsas_aceptaciones": len(falsas_aceptaciones),
        },
        # Variable DEPENDIENTE (Cumplimiento del protocolo) -- mismos eventos,
        # solo reclasificados. Ver docstring del módulo.
        "variable_dependiente": {
            "pct_cumplimiento_protocolo": pct(aciertos, total),
            "n_incumplimientos": incumplimientos,
        },
    }


def _precision_por_prenda(filas):
    """Para cada una de las 3 prendas, matriz de confusión entre lo esperado
    (fijado por el investigador vía dirección+escenario, _esperado_por_prenda)
    y lo que decidió el modelo (_detectado_por_prenda -- presencia o
    completitud según corresponda, ver esa función) -- independiente del
    resultado global. Excluye automáticamente las filas con escenario
    "incompleto" legacy (sin prenda específica) o no reconocido, porque para
    esas no se sabe qué se esperaba por prenda."""
    resultado = {}
    n_excluidas_por_prenda = 0
    datos_por_prenda = {p: {"tp": 0, "tn": 0, "fp": 0, "fn": 0} for p in PRENDAS}

    for f in filas:
        esperado = _esperado_por_prenda(f["esclusa"], f["escenario"])
        if esperado is None:
            n_excluidas_por_prenda += 1
            continue
        for p in PRENDAS:
            detectado = _detectado_por_prenda(f, p)
            verdad = esperado[p]
            if verdad and detectado:
                datos_por_prenda[p]["tp"] += 1
            elif (not verdad) and (not detectado):
                datos_por_prenda[p]["tn"] += 1
            elif (not verdad) and detectado:
                datos_por_prenda[p]["fp"] += 1  # detección falsa (ve la prenda/completa, pero no debía)
            else:
                datos_por_prenda[p]["fn"] += 1  # no detectó/no completó una prenda que sí debía verse

    def pct(n, d):
        return round(100 * n / d, 2) if d else None

    for p in PRENDAS:
        d = datos_por_prenda[p]
        total_p = d["tp"] + d["tn"] + d["fp"] + d["fn"]
        resultado[p] = {
            "n_total": total_p,
            "precision_deteccion_pct": pct(d["tp"] + d["tn"], total_p),  # % de veces que decidió bien (presente/completo o ausente/incompleto)
            "pct_detecciones_falsas": pct(d["fp"], total_p),  # vio la prenda/completa sin que debiera estar
            "pct_detecciones_perdidas": pct(d["fn"], total_p),  # no vio/no completó la prenda debiendo estar
            "conteos": dict(d),
        }

    return resultado, n_excluidas_por_prenda


def _stats_confianza(valores):
    if not valores:
        return None
    return {
        "n": len(valores),
        "promedio_pct": round(statistics.mean(valores), 2),
        "min_pct": round(min(valores), 2),
        "max_pct": round(max(valores), 2),
    }


def _resumen_deteccion_objetos(filas):
    """Cantidad de objetos (cajas) que devolvió YOLOv11 por evento, y la
    confianza (score, en %) con la que detectó cada clase cuando sí la
    detectó. Diagnóstico del modelo — no reemplaza 'precision_por_prenda'
    (esa compara contra la verdad fijada por el investigador y es la que
    corresponde a los indicadores oficiales del plan). Filas sin el dato
    (modo manual de logger_csv_epp.py) no aportan a este promedio."""
    n_objetos = [
        int(f["num_objetos_detectados"]) for f in filas
        if str(f.get("num_objetos_detectados", "")).strip() != ""
    ]
    promedio_objetos = round(statistics.mean(n_objetos), 2) if n_objetos else None

    confianza_por_prenda = {}
    for p in PRENDAS:
        campo = f"confianza_{p}_pct"
        valores = [
            float(f[campo]) for f in filas
            if str(f.get(campo, "")).strip() != ""
        ]
        confianza_por_prenda[p] = _stats_confianza(valores)

    return {
        "n_con_dato": len(n_objetos),
        "promedio_objetos_detectados_por_evento": promedio_objetos,
        "confianza_por_prenda": confianza_por_prenda,
    }


def _resumen_direccion(filas_direccion):
    precision_prendas, n_excluidas = _precision_por_prenda(filas_direccion)
    return {
        **_bloque_confusion_global(filas_direccion),
        "tiempo_respuesta": _tiempos_respuesta(filas_direccion),
        "precision_por_prenda": precision_prendas,
        "n_incompleto_sin_prenda_legacy": n_excluidas,
        "deteccion_objetos": _resumen_deteccion_objetos(filas_direccion),
    }


# ---------- función pública ----------
def calcular_indicadores(ruta_csv):
    """Devuelve un dict con el resumen de Dimensión 2 (ingreso), Dimensión 3
    (egreso) y el desglose por participante dentro de cada una. Las filas con
    esclusa == "control_no_autorizado" NO se incluyen aquí -- usa
    calcular_control_secuencial() para esas."""
    filas_todas = _leer_filas(ruta_csv)
    if not filas_todas:
        raise ValueError(f"{ruta_csv} no tiene filas registradas todavía.")

    filas_validas = [f for f in filas_todas if _to_bool(f.get("valido", "True"))]
    n_excluidas_invalidas = len(filas_todas) - len(filas_validas)

    filas_epp = [f for f in filas_validas if f["esclusa"] in DIRECCIONES_EPP]
    if not filas_epp:
        raise ValueError(
            f"{ruta_csv} no tiene ninguna fila válida con esclusa='ingreso' o 'egreso' -- "
            "revisa si solo corriste eventos de control_no_autorizado hasta ahora."
        )

    resumen = {
        "archivo": ruta_csv,
        "n_filas_excluidas_invalidas": n_excluidas_invalidas,
        "dimension2_ingreso": None,
        "dimension3_egreso": None,
    }

    for direccion, clave in (("ingreso", "dimension2_ingreso"), ("egreso", "dimension3_egreso")):
        filas_dir = [f for f in filas_epp if f["esclusa"] == direccion]
        if not filas_dir:
            resumen[clave] = None
            continue
        bloque = _resumen_direccion(filas_dir)
        bloque["por_participante"] = {}
        grupos_participante = defaultdict(list)
        for f in filas_dir:
            grupos_participante[f["participante"]].append(f)
        for participante, grupo in grupos_participante.items():
            bloque["por_participante"][participante] = _resumen_direccion(grupo)
        resumen[clave] = bloque

    return resumen


def calcular_control_secuencial(ruta_csv):
    """Resumen de los 10 eventos de control secuencial (esclusa ==
    'control_no_autorizado') -- NO mide detección de EPP, mide si el sistema
    bloqueó correctamente un acceso sin autorización previa. 'cumple' aquí
    significa "bloqueó correctamente"."""
    filas_todas = _leer_filas(ruta_csv)
    filas_validas = [f for f in filas_todas if _to_bool(f.get("valido", "True"))]
    filas_control = [f for f in filas_validas if f["esclusa"] == "control_no_autorizado"]
    if not filas_control:
        return {"archivo": ruta_csv, "n_total": 0}

    bloqueados_bien = [f for f in filas_control if _to_bool(f["cumple_protocolo"])]
    fallos = [f for f in filas_control if not _to_bool(f["cumple_protocolo"])]
    total = len(filas_control)

    return {
        "archivo": ruta_csv,
        "n_total": total,
        "n_bloqueados_correctamente": len(bloqueados_bien),
        "n_fallos_de_bloqueo": len(fallos),
        "pct_bloqueo_correcto": round(100 * len(bloqueados_bien) / total, 2) if total else None,
        "tiempo_respuesta": _tiempos_respuesta(filas_control),
    }


# ---------- impresión en consola ----------
def _imprimir_bloque(titulo, bloque):
    print(f"\n{titulo}")
    print(f"  n = {bloque['n_total']}  (completo: {bloque['n_completo']}, incompleto: {bloque['n_incompleto']})")
    if bloque["n_incompleto_sin_prenda_legacy"]:
        print(
            f"  AVISO: {bloque['n_incompleto_sin_prenda_legacy']} fila(s) con escenario "
            "'incompleto' legacy (sin prenda específica) -- excluidas del desglose por prenda."
        )
    print("  -- Cumplimiento global --")
    print(f"  % precisión general:        {bloque['precision_general_pct']}")
    print(f"  % aceptaciones correctas:   {bloque['aceptaciones_correctas_pct']}  ({bloque['conteos']['aceptaciones_correctas']}/{bloque['n_completo']})")
    print(f"  % falsos rechazos:          {bloque['falsos_rechazos_pct']}  ({bloque['conteos']['falsos_rechazos']}/{bloque['n_completo']})")
    print(f"  % rechazos correctos:       {bloque['rechazos_correctos_pct']}  ({bloque['conteos']['rechazos_correctos']}/{bloque['n_incompleto']})")
    print(f"  % falsas aceptaciones:      {bloque['falsas_aceptaciones_pct']}  ({bloque['conteos']['falsas_aceptaciones']}/{bloque['n_incompleto']})")
    vd = bloque["variable_dependiente"]
    print("  -- Variable dependiente (Cumplimiento del protocolo) --")
    print(f"  % que cumple el protocolo:        {vd['pct_cumplimiento_protocolo']}")
    print(f"  N° de incumplimientos detectados: {vd['n_incumplimientos']}")
    print("  -- Precisión por prenda --")
    for p, datos in bloque["precision_por_prenda"].items():
        print(
            f"    {p}: precisión {datos['precision_deteccion_pct']}%  "
            f"(falsas: {datos['pct_detecciones_falsas']}%, perdidas: {datos['pct_detecciones_perdidas']}%, n={datos['n_total']})"
        )
    t = bloque["tiempo_respuesta"]
    if t:
        print(f"  Tiempo de respuesta: media {t['media_ms']} ms, mediana {t['mediana_ms']} ms, "
              f"desv. estándar {t['desv_estandar_ms']} ms, rango [{t['min_ms']}, {t['max_ms']}] (n={t['n']})")
    dobj = bloque.get("deteccion_objetos")
    if dobj and dobj["n_con_dato"]:
        print("  -- Diagnóstico de detección YOLOv11 (NO es un indicador oficial del plan) --")
        print(f"  Promedio de objetos detectados por evento: {dobj['promedio_objetos_detectados_por_evento']} (n={dobj['n_con_dato']})")
        for p, s in dobj["confianza_por_prenda"].items():
            if s:
                print(f"    Confianza promedio '{p}': {s['promedio_pct']}% (min {s['min_pct']}%, max {s['max_pct']}%, n={s['n']})")
            else:
                print(f"    Confianza '{p}': sin datos (nunca se detectó con confianza registrada)")


def imprimir_resumen(resumen, resumen_control=None):
    print(f"=== Indicadores Dimensión 2/3 — {resumen['archivo']} ===")
    if resumen.get("n_filas_excluidas_invalidas"):
        print(
            f"AVISO: se excluyeron {resumen['n_filas_excluidas_invalidas']} fila(s) con "
            "valido=False (repeticiones descartadas desde la interfaz) de TODOS los cálculos."
        )

    if resumen["dimension2_ingreso"]:
        print("\n########## DIMENSIÓN 2 — INGRESO (colocación de EPP) ##########")
        _imprimir_bloque("GLOBAL", resumen["dimension2_ingreso"])
        print("\n--- Desglose por participante ---")
        for participante, bloque in sorted(resumen["dimension2_ingreso"]["por_participante"].items()):
            _imprimir_bloque(participante, bloque)
    else:
        print("\n(Sin datos de ingreso todavía)")

    if resumen["dimension3_egreso"]:
        print("\n########## DIMENSIÓN 3 — EGRESO (retiro de EPP) ##########")
        _imprimir_bloque("GLOBAL", resumen["dimension3_egreso"])
        print("\n--- Desglose por participante ---")
        for participante, bloque in sorted(resumen["dimension3_egreso"]["por_participante"].items()):
            _imprimir_bloque(participante, bloque)
    else:
        print("\n(Sin datos de egreso todavía)")

    if resumen_control and resumen_control.get("n_total"):
        print("\n########## CONTROL SECUENCIAL (acceso no autorizado) ##########")
        print(f"  n = {resumen_control['n_total']}")
        print(f"  % bloqueado correctamente: {resumen_control['pct_bloqueo_correcto']} "
              f"({resumen_control['n_bloqueados_correctamente']}/{resumen_control['n_total']})")
        print(f"  N° de fallos de bloqueo:   {resumen_control['n_fallos_de_bloqueo']}")
        t = resumen_control["tiempo_respuesta"]
        if t:
            print(f"  Tiempo de respuesta: media {t['media_ms']} ms, mediana {t['mediana_ms']} ms (n={t['n']})")


# ---------- punto de entrada ----------
if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python indicadores_dimension2y3.py <ruta_al_csv>")
        sys.exit(1)
    ruta = sys.argv[1]
    imprimir_resumen(calcular_indicadores(ruta), calcular_control_secuencial(ruta))
