"""Registro en CSV de los intentos de ingreso/egreso para las Dimensiones 2
y 3 (detección y verificación de retiro de EPP).

Se abre un "bloque" una sola vez por participante/escenario/esclusa, y
dentro del bloque solo se registra el resultado de cada repetición — el
número de repetición se lleva solo. Una repetición puede marcarse como
inválida y repetirse sin perder el registro de que pasó algo (queda en el
CSV con valido=False, la siguiente repetición exitosa reusa el mismo
número). `indicadores_dimension2y3.py` filtra por valido=True.

Columnas del CSV (una fila por intento, válido o no):
    timestamp                — fecha/hora en que se registra la fila
    esclusa                  — "ingreso" o "egreso"
    participante              — identificador del participante (p.ej. "P1", "P2", "no_autorizado")
    escenario                — "completo", "incompleto", o "control_no_autorizado"
    repeticion                — número de repetición dentro del bloque (1..N)
    valido                    — True/False — False si la repetición se descartó y se repitió
    mascarilla_detectada      — True/False
    bata_detectada            — True/False
    guantes_detectada         — True/False — presencia: al menos 1 guante visible
    num_guantes_detectados    — cuántas cajas de clase "guantes" pasaron el filtro
                                de confianza (0, 1, 2+). En ingreso el sistema exige
                                >=2 (config.NUM_GUANTES_REQUERIDOS_INGRESO) para
                                considerar "guantes" completo — ver validador_epp.py
                                (ResultadoValidacion.guantes_completo).
    num_objetos_detectados    — cantidad total de cajas que devolvió YOLOv11 para
                                ese fotograma. Diagnóstico del modelo, no es un
                                indicador del plan.
    confianza_mascarilla_pct  — score de confianza de YOLOv11 (%, 0-100) para la
    confianza_bata_pct          caja de mayor confianza de esa clase en ese fotograma;
    confianza_guantes_pct       vacío si la clase no se detectó con confianza
                                suficiente. Viene de ResultadoValidacion.confianzas
                                (validador_epp.py); es diagnóstico de detección, no
                                la 'precisión por prenda' de indicadores_dimension2y3.py.
    cumple_protocolo          — True/False — decisión final
    tiempo_respuesta_s        — segundos desde que se detectó presencia hasta la decisión
    resultado                 — "aceptado" o "rechazado"
    observaciones              — texto libre

Uso como módulo (lo usa interfaz_epp.py):
    from logger_csv_epp import LoggerEPP

    logger = LoggerEPP("registro_epp.csv")
    bloque = logger.nuevo_bloque(esclusa="ingreso", participante="P1", escenario="completo")
    bloque.registrar(
        mascarilla_detectada=True, bata_detectada=True, guantes_detectada=True,
        cumple_protocolo=True, tiempo_respuesta_s=1.84, resultado="aceptado",
        num_guantes_detectados=2,
    )
    # si algo salió mal en esa repetición y hay que repetirla:
    bloque.descartar_ultima(observaciones="camara se congelo")
    bloque.registrar(...)  # vuelve a usar el mismo número de repetición

También se puede correr como script independiente, para probarlo o para
tomar pruebas A MANO antes de que interfaz_epp.py esté listo:
    python logger_csv_epp.py
"""

import csv
import time
from pathlib import Path
from typing import Optional

# ---------- columnas del CSV ----------
COLUMNAS = [
    "timestamp", "esclusa", "participante", "escenario", "repeticion", "valido",
    "mascarilla_detectada", "bata_detectada", "guantes_detectada",
    "num_guantes_detectados",
    "num_objetos_detectados",
    "confianza_mascarilla_pct", "confianza_bata_pct", "confianza_guantes_pct",
    "cumple_protocolo", "tiempo_respuesta_s", "resultado", "observaciones",
]


# ---------- escritura del CSV ----------
class LoggerEPP:
    """Envoltorio del archivo CSV — crea el encabezado si el archivo no
    existe todavía, y expone `nuevo_bloque(...)` para registrar una tanda
    de repeticiones bajo el mismo participante/escenario/esclusa."""

    def __init__(self, ruta_csv: str):
        self.ruta_csv = Path(ruta_csv)
        self.ruta_csv.parent.mkdir(parents=True, exist_ok=True)
        # Comprueba tamaño 0 además de exists(): un archivo vacío (creado a
        # mano o por un paso anterior) no debe tomarse como "ya tiene
        # encabezado".
        if not self.ruta_csv.exists() or self.ruta_csv.stat().st_size == 0:
            with open(self.ruta_csv, "w", newline="", encoding="utf-8") as f:
                csv.DictWriter(f, fieldnames=COLUMNAS).writeheader()

    def _escribir_fila(self, fila: dict):
        # csv.DictWriter: si se agrega una columna a COLUMNAS sin pasar el
        # valor aquí, o se pasa una llave fuera de COLUMNAS, falla con un
        # error claro en vez de desalinear valores en silencio.
        with open(self.ruta_csv, "a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=COLUMNAS).writerow(
                {c: fila.get(c, "") for c in COLUMNAS}
            )

    def nuevo_bloque(self, esclusa: str, participante: str, escenario: str):
        return BloqueDePruebas(self, esclusa, participante, escenario)


# ---------- bloque de repeticiones ----------
class BloqueDePruebas:
    """Una tanda de repeticiones bajo el mismo participante/escenario/
    esclusa — lleva el número de repetición solo, para no tener que
    pasarlo a mano en cada llamada."""

    def __init__(self, logger: LoggerEPP, esclusa: str, participante: str, escenario: str):
        self._logger = logger
        self.esclusa = esclusa
        self.participante = participante
        self.escenario = escenario
        self._repeticion_actual = 1

    @property
    def repeticion_actual(self) -> int:
        return self._repeticion_actual

    def registrar(
        self,
        mascarilla_detectada: bool,
        bata_detectada: bool,
        guantes_detectada: bool,
        cumple_protocolo: bool,
        tiempo_respuesta_s: float,
        resultado: str,
        observaciones: str = "",
        num_objetos_detectados: int = 0,
        num_guantes_detectados: int = 0,
        confianzas_fraccion: Optional[dict] = None,
    ) -> int:
        """Registra la repetición actual como válida y avanza el contador.
        Devuelve el número de repetición que se acaba de registrar.

        num_guantes_detectados: cuántas cajas de clase "guantes" pasaron el
        filtro de confianza — pásale resultado_val.num_guantes_detectados
        (validador_epp.py).

        num_objetos_detectados / confianzas_fraccion: diagnóstico crudo de
        YOLOv11 para ese fotograma. confianzas_fraccion usa las mismas
        llaves que validador_epp.CLASES_REQUERIDAS, valores en fracción
        (0-1) o None; aquí se convierten a porcentaje (0-100). Si no se
        pasa (p.ej. control_no_autorizado, donde no corre el detector),
        quedan vacíos."""
        confianzas_fraccion = confianzas_fraccion or {}
        repeticion = self._repeticion_actual
        self._logger._escribir_fila({
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "esclusa": self.esclusa,
            "participante": self.participante,
            "escenario": self.escenario,
            "repeticion": repeticion,
            "valido": True,
            "mascarilla_detectada": mascarilla_detectada,
            "bata_detectada": bata_detectada,
            "guantes_detectada": guantes_detectada,
            "num_guantes_detectados": num_guantes_detectados,
            "num_objetos_detectados": num_objetos_detectados,
            "confianza_mascarilla_pct": self._pct(confianzas_fraccion.get("mascarilla")),
            "confianza_bata_pct": self._pct(confianzas_fraccion.get("bata")),
            "confianza_guantes_pct": self._pct(confianzas_fraccion.get("guantes")),
            "cumple_protocolo": cumple_protocolo,
            "tiempo_respuesta_s": round(tiempo_respuesta_s, 3),
            "resultado": resultado,
            "observaciones": observaciones,
        })
        self._repeticion_actual += 1
        return repeticion

    @staticmethod
    def _pct(valor_fraccion):
        """0.934 -> 93.4 ; None -> '' (vacío en el CSV, no se detectó esa
        clase con confianza suficiente)."""
        if valor_fraccion is None:
            return ""
        return round(valor_fraccion * 100, 2)

    def descartar_ultima(self, observaciones: str = ""):
        """Marca la repetición actual como INVÁLIDA (por una razón ajena a
        lo que se mide: tropiezo, corte de cámara, etc.) y NO avanza el
        contador — la siguiente llamada a registrar() reusa el mismo
        número de repetición. Queda igual un registro en el CSV de que
        pasó algo, para que no se pierda del todo."""
        self._logger._escribir_fila({
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "esclusa": self.esclusa,
            "participante": self.participante,
            "escenario": self.escenario,
            "repeticion": self._repeticion_actual,
            "valido": False,
            "observaciones": observaciones or "repetición descartada",
        })


# ---------- modo manual (terminal, sin interfaz) ----------
def _modo_manual():
    """Permite tomar pruebas a mano desde la terminal, tecleando los
    resultados de cada repetición."""
    ruta = input("Ruta del CSV (ENTER para 'registro_epp.csv'): ").strip() or "registro_epp.csv"
    logger = LoggerEPP(ruta)

    while True:
        print("\n--- Nuevo bloque ---")
        esclusa = input("Esclusa (ingreso/egreso): ").strip()
        participante = input("Participante (p.ej. P1, P2, no_autorizado): ").strip()
        escenario = input("Escenario (completo/incompleto/control_no_autorizado): ").strip()
        n_repeticiones = int(input("¿Cuántas repeticiones vas a tomar en este bloque?: ").strip())

        bloque = logger.nuevo_bloque(esclusa, participante, escenario)
        while bloque.repeticion_actual <= n_repeticiones:
            print(f"\nRepetición {bloque.repeticion_actual}/{n_repeticiones}")
            cmd = input("ENTER para registrar, 'd' para descartar esta repetición, 'q' para salir del bloque: ").strip().lower()
            if cmd == "q":
                break
            if cmd == "d":
                obs = input("Observación (por qué se descarta): ").strip()
                bloque.descartar_ultima(observaciones=obs)
                continue

            mascarilla = input("  ¿Mascarilla detectada? (s/n): ").strip().lower() == "s"
            bata = input("  ¿Bata detectada? (s/n): ").strip().lower() == "s"
            num_guantes = int(input("  ¿Cuántos guantes detectados? (0/1/2): ").strip() or "0")
            guantes = num_guantes >= 1
            cumple = mascarilla and bata and (num_guantes >= 2 if esclusa == "ingreso" else not guantes)
            tiempo = float(input("  Tiempo de respuesta (segundos): ").strip())
            resultado = "aceptado" if cumple else "rechazado"
            obs = input("  Observaciones (opcional): ").strip()
            rep = bloque.registrar(
                mascarilla, bata, guantes, cumple, tiempo, resultado, obs,
                num_guantes_detectados=num_guantes,
            )
            print(f"  -> Registrado como repetición {rep}, resultado: {resultado}")

        otro = input("\n¿Otro bloque? (s/n): ").strip().lower()
        if otro != "s":
            break

    print(f"\nListo. CSV en: {logger.ruta_csv.resolve()}")


# ---------- punto de entrada ----------
if __name__ == "__main__":
    _modo_manual()
