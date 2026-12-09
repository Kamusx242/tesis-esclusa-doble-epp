"""Suaviza las detecciones de YOLOv11 a lo largo de varios fotogramas para
filtrar parpadeos de un solo frame ruidoso. No sustituye al fine-tuning ni a
validador_epp.py — se añade encima de ambos: el modelo sigue corriendo igual
sobre cada fotograma, esto solo decide si una clase se considera "estable"
exigiendo que haya aparecido en varios de los últimos fotogramas.

Uso típico (ver integración completa en interfaz_epp.py):
    self.estabilizador = EstabilizadorDeteccion(tamano_ventana=8, minimo_en_ventana=5)
    # en cada fotograma:
    self.estabilizador.actualizar(clases_detectadas_este_frame)
    # al decidir (botón "Validar ahora" o disparo automático de producción):
    if self.estabilizador.esta_estable("guantes"):
        ...
    # al iniciar un bloque nuevo o cambiar de modo:
    self.estabilizador.reiniciar()
"""

from collections import deque


# ---------- estabilizador por ventana de fotogramas ----------
class EstabilizadorDeteccion:
    """Exige que una clase aparezca en al menos `minimo_en_ventana` de los
    últimos `tamano_ventana` fotogramas para considerarla detectada de forma
    estable, filtrando parpadeos de un solo fotograma ruidoso."""

    # ---- inicialización ----
    def __init__(self, tamano_ventana: int = 8, minimo_en_ventana: int = 5):
        if minimo_en_ventana > tamano_ventana:
            raise ValueError("minimo_en_ventana no puede ser mayor que tamano_ventana")
        self.tamano_ventana = tamano_ventana
        self.minimo_en_ventana = minimo_en_ventana
        self.historial = deque(maxlen=tamano_ventana)

    # ---- actualización y consulta ----
    def actualizar(self, clases_detectadas_este_frame) -> None:
        """clases_detectadas_este_frame: iterable de strings con los nombres
        de clase presentes en el fotograma actual. Admite nombres sintéticos
        propios (p. ej. "guantes_completo") además de los de YOLO — ver
        integración en interfaz_epp.py."""
        self.historial.append(set(clases_detectadas_este_frame))

    def esta_estable(self, nombre_clase: str) -> bool:
        if not self.historial:
            return False
        apariciones = sum(1 for frame in self.historial if nombre_clase in frame)
        return apariciones >= self.minimo_en_ventana

    def reiniciar(self) -> None:
        self.historial.clear()
