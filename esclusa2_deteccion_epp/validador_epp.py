"""Decide si una persona cumple el protocolo de EPP a partir de las
detecciones que devuelve detector_epp.py sobre un fotograma.

La condición de "cumple" es distinta según la dirección:
  - "ingreso" (Objetivo 2): cumple si las 3 prendas (mascarilla, bata,
    guantes) están puestas. Para "guantes" se exige detectar ambas manos
    (num_guantes_detectados >= num_guantes_requeridos, por defecto 2) — no
    basta con un solo guante puesto.
  - "egreso" (Objetivo 3): cumple si las 3 prendas ya no se detectan. Para
    "guantes" basta con que quede uno puesto (presencia simple, no el
    conteo de 2) para que no se considere retirado — más estricto que el
    chequeo de ingreso, porque un falso negativo aquí confirmaría un
    retiro que no ocurrió.

Filtra las detecciones por confianza mínima aquí mismo, sin depender de
cómo esté configurado internamente detector_epp.py. Para mascarilla/bata
se usa la caja de mayor confianza si hay varias; para "guantes" además se
cuentan cuántas cajas pasaron el filtro (num_guantes_detectados), que es
lo que decide guantes_completo en ingreso.

Anclaje a manos reales (cajas_manos), opcional: contar cajas de "guantes"
sin más tiene un hueco — una caja fantasma (p. ej. sobre la manga/bata, ver
detector_manos.py) junto con un guante real puesto da un conteo de 2 por
error. Si se pasa cajas_manos (cajas (x1,y1,x2,y2) de manos reales,
típicamente de detector_manos.DetectorManos) a validar(), cada caja de
"guantes" cuyo centro no caiga dentro de ninguna caja de mano se descarta
antes de contar. Si cajas_manos es None (default), cuenta todas las cajas
de "guantes" que pasen el filtro de confianza, sin chequeo espacial.

Uso:
    from validador_epp import ValidadorEPP
    import config

    validador = ValidadorEPP(
        confianza_min=config.YOLO_CONFIANZA_MIN,
        num_guantes_requeridos=config.NUM_GUANTES_REQUERIDOS_INGRESO,
    )
    resultado = validador.validar(detecciones, direccion="ingreso")
    # resultado.cumple_protocolo -> True/False
    # resultado.mascarilla_detectada / .bata_detectada -> True/False
    # resultado.guantes_detectada -> True/False (presencia: al menos 1 guante)
    # resultado.num_guantes_detectados -> int (0, 1, 2+) -- YA filtrado por anclaje si se usó
    # resultado.num_guantes_descartados_por_anclaje -> int (0 si no se usó cajas_manos)
    # resultado.guantes_completo -> True/False (num_guantes_detectados >= num_guantes_requeridos)
    # resultado.confianzas -> {"mascarilla": float|None, "bata": float|None, "guantes": float|None}

    # Con anclaje a manos reales (config.USAR_ANCLAJE_MANOS=True):
    resultado = validador.validar(detecciones, direccion="ingreso", cajas_manos=cajas)

Quien instancie esta clase (interfaz_epp.py) debe pasar
num_guantes_requeridos=config.NUM_GUANTES_REQUERIDOS_INGRESO: el valor por
defecto del constructor (2) es solo un respaldo, no reemplaza la constante
en config.py.
"""

from dataclasses import dataclass

CLASES_REQUERIDAS = ("mascarilla", "bata", "guantes")
DIRECCIONES_VALIDAS = ("ingreso", "egreso")


# ---------- utilidades geométricas (anclaje a manos) ----------


def _centro_caja(caja):
    x1, y1, x2, y2 = caja
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


def _punto_dentro_de_caja(punto, caja):
    px, py = punto
    x1, y1, x2, y2 = caja
    return x1 <= px <= x2 and y1 <= py <= y2


# ---------- resultado de validación ----------
@dataclass
class ResultadoValidacion:
    direccion: str  # "ingreso" o "egreso"
    mascarilla_detectada: bool
    bata_detectada: bool
    guantes_detectada: bool  # presencia: al menos 1 guante visible (se usa en egreso y para mostrar en pantalla)
    num_guantes_detectados: int  # cuántas cajas de clase "guantes" pasaron el filtro de confianza Y, si se usó anclaje, el chequeo de mano real (0, 1, 2+)
    guantes_completo: bool  # True si num_guantes_detectados >= num_guantes_requeridos (lo que decide ingreso)
    cumple_protocolo: bool
    confianzas: dict  # {"mascarilla": float|None, "bata": float|None, "guantes": float|None}
    num_guantes_descartados_por_anclaje: int = 0  # cajas de "guantes" descartadas por no caer sobre ninguna mano real (0 si no se usó cajas_manos)


# ---------- validador EPP ----------
class ValidadorEPP:
    def __init__(self, confianza_min, num_guantes_requeridos: int = 2):
        self.confianza_min = confianza_min
        self.num_guantes_requeridos = num_guantes_requeridos

    def validar(self, detecciones: list, direccion: str, cajas_manos: list = None) -> ResultadoValidacion:
        """detecciones: la lista que devuelve detector_epp.py (DetectorEPP.detectar),
        cada elemento un dict con al menos 'clase', 'confianza' y, si se va a
        usar cajas_manos, también 'caja_xyxy' (lo que ya devuelve detector_epp.py).
        direccion: "ingreso" (Objetivo 2) o "egreso" (Objetivo 3).
        cajas_manos: opcional, lista de cajas (x1,y1,x2,y2) de manos reales
        (ver detector_manos.py) — si se pasa, ancla cada caja de "guantes" a
        una mano real antes de contarla (ver docstring del módulo)."""
        if direccion not in DIRECCIONES_VALIDAS:
            raise ValueError(f"direccion debe ser 'ingreso' o 'egreso', recibido: {direccion!r}")

        mejor_confianza = {clase: None for clase in CLASES_REQUERIDAS}
        num_guantes = 0
        num_guantes_descartados = 0
        for d in detecciones:
            clase = d.get("clase")
            confianza = d.get("confianza", 0.0)
            if clase not in CLASES_REQUERIDAS:
                continue
            if confianza < self.confianza_min:
                continue
            if clase == "guantes":
                if cajas_manos is not None:
                    caja_guante = d.get("caja_xyxy")
                    anclada = caja_guante is not None and any(
                        _punto_dentro_de_caja(_centro_caja(caja_guante), caja_mano)
                        for caja_mano in cajas_manos
                    )
                    if not anclada:
                        num_guantes_descartados += 1
                        continue  # no cuenta para num_guantes NI para mejor_confianza["guantes"]
                num_guantes += 1
            if mejor_confianza[clase] is None or confianza > mejor_confianza[clase]:
                mejor_confianza[clase] = confianza

        mascarilla = mejor_confianza["mascarilla"] is not None
        bata = mejor_confianza["bata"] is not None
        guantes_presente = mejor_confianza["guantes"] is not None
        guantes_completo = num_guantes >= self.num_guantes_requeridos

        if direccion == "ingreso":
            # Objetivo 2: deben estar las 3 puestas para autorizar el paso.
            # "guantes" exige AMBAS manos (guantes_completo), no solo presencia.
            cumple = mascarilla and bata and guantes_completo
        else:
            # Objetivo 3: ninguna de las 3 debe seguir detectándose (retiro
            # correcto) para autorizar el paso a la zona libre de
            # contaminación. Para "guantes" basta con que quede UNO puesto
            # (guantes_presente) para que no cumpla — a propósito más
            # estricto que el chequeo de ingreso, porque dejar pasar un
            # retiro incompleto es el error más peligroso aquí.
            cumple = not (mascarilla or bata or guantes_presente)

        return ResultadoValidacion(
            direccion=direccion,
            mascarilla_detectada=mascarilla,
            bata_detectada=bata,
            guantes_detectada=guantes_presente,
            num_guantes_detectados=num_guantes,
            guantes_completo=guantes_completo,
            cumple_protocolo=cumple,
            confianzas=mejor_confianza,
            num_guantes_descartados_por_anclaje=num_guantes_descartados,
        )
