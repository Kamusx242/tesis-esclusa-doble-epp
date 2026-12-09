"""interfaz_epp.py — GUI de esclusa 2 (PySide6): detección de EPP en el
ingreso y verificación de retiro en el egreso (Objetivos 2 y 3).

Dos modos, nunca mezclados:

  - "Prueba formal" (manual): arma un bloque (dirección + participante +
    escenario) una vez, y cada clic en "Validar ahora" registra una
    repetición en el CSV formal. La dirección la elige el investigador
    directamente -- permite probar EPP sin pasar por esclusa 1 cada vez.
    Para "control_no_autorizado" sí se llama a
    estado_acceso.detectar_presencia_en_habitacion(), porque eso es lo que
    se está probando.

    Con la casilla "Ignorar control secuencial" desactivada,
    "ingreso"/"egreso" también actualizan el aforo real
    (intentar_abrir_ingreso() / finalizar_retiro_y_egreso()) y consumen
    cualquier token esclusa1_autorizado pendiente del lado de Objetivo 1
    (reiniciar_autorizacion_esclusa1()), igual que en Producción. Con la
    casilla activada (default, usado en las 60 pruebas de EPP) el aforo y
    el token no se tocan.

    En Producción, un egreso con 0 detecciones solo se acepta si en ese
    mismo ciclo de retiro ya se vio a la persona con algo de EPP puesto —
    la heurística de presencia por diferencia de fondo puede dispararse
    sin que haya una persona.

    El clic en "Validar ahora" no valida de inmediato: arranca una cuenta
    regresiva (CONTEO_REGRESIVO_VALIDAR_AHORA_S) para que el investigador
    se acomode frente a la cámara antes de capturar el fotograma real.

  - "Producción" (automático, sin botones): el modelo solo detecta prendas,
    no personas, así que la presencia se infiere con diferencia de fondo
    (cv2.absdiff). Tras DWELL_SEGUNDOS_PARA_VALIDAR segundos de presencia
    estable, dispara detectar_presencia_en_habitacion(ignorar_control_secuencial=False)
    y corre la validación de EPP según la dirección que resulte. Registra en
    un CSV separado (RUTA_CSV_PRODUCCION_EPP) para no contaminar los datos
    formales.
"""

import os
import subprocess
import sys
import time
from datetime import datetime

import cv2
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QVBoxLayout, QWidget,
)

import config
import estado_acceso
from estabilizador_deteccion import EstabilizadorDeteccion
from camara_rtsp import CamaraRTSP
from detector_epp import DetectorEPP
from detector_manos import DetectorManos
from esp32_client import ESP32Client
from generar_reporte_excel_epp import generar_reporte
from logger_csv_epp import LoggerEPP
from validador_epp import ValidadorEPP

# ---------- Modo producción ----------
DWELL_SEGUNDOS_PARA_VALIDAR = 5.0
REINTENTO_SEGUNDOS_TRAS_RECHAZO_EPP = 3.0  # tiempo para corregirse sin salir del encuadre
INTERVALO_DETECCION_EN_VIVO_MS = 400

# Heurística de presencia por diferencia de fondo (no hay clase "persona" en el modelo de EPP).
UMBRAL_DIFERENCIA_FONDO = 25
UMBRAL_AREA_PRESENCIA_FRAC = 0.03
DWELL_TOLERANCIA_PX = 60
TASA_ADAPTACION_FONDO = 0.02

# Seguro anti-bloqueo si la heurística de presencia nunca confirma que la persona se fue.
TIMEOUT_ESPERA_SALIDA_S = 15.0

RUTA_CSV_PRODUCCION_EPP = os.path.join(
    os.path.dirname(config.RUTA_CSV_EVENTOS_EPP), "eventos_produccion_esclusa2.csv"
)

ANCHO_VISTA_PREVIA = 960

# Cuenta regresiva de "Validar ahora" en modo prueba formal (el investigador opera solo).
CONTEO_REGRESIVO_VALIDAR_AHORA_S = 5

# Un color por clase (BGR, mismo criterio que verificar_clases_visual.py).
COLOR_POR_CLASE_BGR = {
    "mascarilla": (0, 0, 255),
    "bata": (0, 200, 0),
    "guantes": (255, 120, 30),
}
COLOR_POR_CLASE_DEFECTO_BGR = (0, 210, 210)

FONT_ESCALA_DETECCION = 1.0
FONT_GROSOR_DETECCION = 3
CAJA_GROSOR_DETECCION = 3

# Evidencia fotográfica por intento registrado — requiere config.CARPETA_CAPTURAS.
_CARPETA_CAPTURAS_FORMAL = os.path.join(config.CARPETA_CAPTURAS, "formal")
_CARPETA_CAPTURAS_PRODUCCION = os.path.join(config.CARPETA_CAPTURAS, "produccion")


def _sanitizar_nombre_archivo(texto):
    """Evita que espacios/acentos del texto escrito a mano rompan el nombre de archivo."""
    return "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in str(texto))


def _dibujar_cajas_detecciones(frame, detecciones):
    """Dibuja cada caja con su color de clase y el texto clase+confianza."""
    for d in detecciones:
        x1, y1, x2, y2 = (int(v) for v in d["caja_xyxy"])
        color = COLOR_POR_CLASE_BGR.get(d["clase"], COLOR_POR_CLASE_DEFECTO_BGR)
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, CAJA_GROSOR_DETECCION)

        texto = f"{d['clase']} {d['confianza']:.2f}"
        (ancho_texto, alto_texto), _ = cv2.getTextSize(
            texto, cv2.FONT_HERSHEY_SIMPLEX, FONT_ESCALA_DETECCION, FONT_GROSOR_DETECCION
        )
        y_texto = max(alto_texto + 6, y1 - 8)
        cv2.rectangle(
            frame, (x1, y_texto - alto_texto - 6), (x1 + ancho_texto + 6, y_texto + 4), color, -1
        )
        cv2.putText(
            frame, texto, (x1 + 3, y_texto), cv2.FONT_HERSHEY_SIMPLEX,
            FONT_ESCALA_DETECCION, (255, 255, 255), FONT_GROSOR_DETECCION,
        )


def _dibujar_overlay_resultado_epp(frame_bgr, detecciones, lineas, color_texto):
    """Cajas de detección + banner de resultado (esquina superior derecha,
    fondo sólido) para que la captura sea evidencia completa por sí sola."""
    frame = frame_bgr.copy()
    if detecciones:
        _dibujar_cajas_detecciones(frame, detecciones)

    font = cv2.FONT_HERSHEY_SIMPLEX
    escala = 0.62
    grosor = 2
    alto_linea = 26
    margen = 10

    anchos_linea = [
        cv2.getTextSize(linea, font, escala, grosor)[0][0] for linea in lineas
    ] or [0]
    ancho_banner = max(anchos_linea) + margen * 2
    alto_banner = alto_linea * (len(lineas) + 1)
    x_inicio = max(0, frame.shape[1] - ancho_banner)

    cv2.rectangle(frame, (x_inicio, 0), (frame.shape[1], alto_banner), (0, 0, 0), -1)
    for i, linea in enumerate(lineas):
        cv2.putText(
            frame, linea, (x_inicio + margen, 24 + i * alto_linea),
            font, escala, color_texto, grosor,
        )
    return frame


def _guardar_captura_evidencia(frame_bgr, detecciones, lineas, resultado_txt, nombre_archivo, carpeta):
    """Guarda el .jpg anotado en `carpeta`. Devuelve None si no hay frame."""
    if frame_bgr is None:
        return None
    color = (0, 200, 0) if resultado_txt == "aceptado" else (0, 0, 220)
    frame_anotado = _dibujar_overlay_resultado_epp(frame_bgr, detecciones, lineas, color)
    os.makedirs(carpeta, exist_ok=True)
    ruta = os.path.join(carpeta, f"{_sanitizar_nombre_archivo(nombre_archivo)}.jpg")
    cv2.imwrite(ruta, frame_anotado)
    return ruta


# ---------- ventana principal (esclusa 2) ----------
class VentanaEPP(QWidget):
    # ---- inicialización ----
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Detección de EPP - Esclusa 2 (Objetivo 2 y 3)")
        self.resize(1420, 840)

        self.camara = CamaraRTSP(config.RTSP_URL)
        self.detector = DetectorEPP(ruta_modelo=config.RUTA_MODELO_EPP, confianza_min=config.YOLO_CONFIANZA_MIN)
        self.validador = ValidadorEPP(
            confianza_min=config.YOLO_CONFIANZA_MIN,
            num_guantes_requeridos=config.NUM_GUANTES_REQUERIDOS_INGRESO,
        )
        # Ancla cada caja de "guantes" a una mano real (MediaPipe) para descartar cajas fantasma.
        self.detector_manos = DetectorManos(
            ruta_modelo=config.RUTA_MODELO_MANOS,
            margen_frac=config.MARGEN_MANO_FRAC,
        ) if config.USAR_ANCLAJE_MANOS else None
        # Suaviza parpadeos de un solo fotograma (ventana de 8, mínimo 5 estables).
        self.estabilizador = EstabilizadorDeteccion(tamano_ventana=8, minimo_en_ventana=5)

        self.esp32_esclusa2 = ESP32Client(
            base_url=config.ESP32_BASE_URL_ESCLUSA2,
            timeout_s=config.ESP32_TIMEOUT_S,
            duracion_apertura_ms=config.ESP32_DURACION_APERTURA_MS,
        )
        # Esclusa 1 se reabre en el egreso -- no hay una tercera puerta.
        self.esp32_esclusa1 = ESP32Client(
            base_url=config.ESP32_BASE_URL_ESCLUSA1,
            timeout_s=config.ESP32_TIMEOUT_S,
            duracion_apertura_ms=config.ESP32_DURACION_APERTURA_MS,
        )

        self.logger_formal = LoggerEPP(config.RUTA_CSV_EVENTOS_EPP)
        self.logger_produccion = LoggerEPP(RUTA_CSV_PRODUCCION_EPP)

        self._ultimo_frame = None
        self._bloque_actual = None

        # Cuenta regresiva de "Validar ahora" (None = no hay una en curso).
        self._conteo_regresivo_restante = None

        # Última detección "en vivo", repintada por _actualizar_frame.
        self._detecciones_en_vivo = []

        # ---- modo producción ----
        self._fondo = None
        self._dwell_inicio = None
        self._dwell_centro_ref = None
        self._esperando_resultado_produccion = False
        # True: exige que la persona salga de cuadro para reactivarse (aceptado / no autorizado).
        # False: usa _cooldown_hasta (EPP incompleto, se puede corregir sin moverse).
        self._bloquear_hasta_que_salga = False
        self._cooldown_hasta = None
        self._limite_espera_salida = None  # seguro anti-bloqueo, ver TIMEOUT_ESPERA_SALIDA_S
        # True si en ESTE ciclo de retiro ya se vio a la persona con algo de EPP puesto --
        # evita aceptar un egreso solo porque el cuadro está vacío (0 detecciones != "se lo quitó").
        self._retiro_epp_confirmado = False

        self._construir_interfaz()

        self._timer_video = QTimer(self)
        self._timer_video.timeout.connect(self._actualizar_frame)
        self._timer_video.start(30)

        self._timer_logica_produccion = QTimer(self)
        self._timer_logica_produccion.timeout.connect(self._tick_produccion)
        self._timer_logica_produccion.start(300)

        self._timer_deteccion_en_vivo = QTimer(self)
        self._timer_deteccion_en_vivo.timeout.connect(self._actualizar_deteccion_en_vivo)
        self._timer_deteccion_en_vivo.start(INTERVALO_DETECCION_EN_VIVO_MS)

        self._timer_conteo_regresivo = QTimer(self)
        self._timer_conteo_regresivo.timeout.connect(self._tick_conteo_regresivo_formal)

    # ---------- construcción de la interfaz ----------
    def _construir_interfaz(self):
        layout_raiz = QHBoxLayout(self)

        columna_video = QVBoxLayout()
        self.lbl_video = QLabel("Conectando a la cámara...")
        self.lbl_video.setAlignment(Qt.AlignCenter)
        self.lbl_video.setMinimumSize(ANCHO_VISTA_PREVIA, int(ANCHO_VISTA_PREVIA * 0.5625))
        self.lbl_video.setStyleSheet("background-color: black; color: white;")
        columna_video.addWidget(self.lbl_video)

        self.lbl_deteccion_en_vivo = QLabel("Detección en vivo: (conectando cámara...)")
        self.lbl_deteccion_en_vivo.setWordWrap(True)
        self.lbl_deteccion_en_vivo.setStyleSheet("color: #cccccc; background-color: #222222; padding: 4px;")
        columna_video.addWidget(self.lbl_deteccion_en_vivo)

        layout_raiz.addLayout(columna_video, stretch=2)

        columna_der = QVBoxLayout()
        layout_raiz.addLayout(columna_der, stretch=1)

        grupo_modo = QGroupBox("Modo de operación")
        layout_modo = QVBoxLayout(grupo_modo)
        self.radio_prueba = QRadioButton("Prueba formal (manual — para las 70 pruebas)")
        self.radio_produccion = QRadioButton("Producción (automático — sin clics)")
        self.radio_prueba.setChecked(True)
        self.radio_prueba.toggled.connect(self._al_cambiar_modo)
        layout_modo.addWidget(self.radio_prueba)
        layout_modo.addWidget(self.radio_produccion)
        columna_der.addWidget(grupo_modo)

        self.grupo_prueba = QGroupBox("Configurar bloque de prueba")
        form_prueba = QFormLayout(self.grupo_prueba)

        self.combo_direccion = QComboBox()
        self.combo_direccion.addItems(["ingreso", "egreso", "control_no_autorizado"])
        form_prueba.addRow("Dirección / escenario especial:", self.combo_direccion)

        self.entrada_participante = QLineEdit()
        self.entrada_participante.setPlaceholderText("p.ej. P1, P2, no_autorizado")
        form_prueba.addRow("Participante:", self.entrada_participante)

        self.combo_escenario = QComboBox()
        # Cada opción fija la prenda anómala (en ingreso: no puesta; en egreso: no retirada aún),
        # para poder calcular precisión por prenda desde el CSV, no solo el cumplimiento global.
        self.combo_escenario.addItems([
            "completo",
            "incompleto_mascarilla",
            "incompleto_bata",
            "incompleto_guantes",
        ])
        form_prueba.addRow("Escenario (EPP):", self.combo_escenario)

        self.chk_ignorar_control = QCheckBox("Ignorar control secuencial")
        self.chk_ignorar_control.setChecked(config.IGNORAR_CONTROL_SECUENCIAL_POR_DEFECTO)
        form_prueba.addRow(self.chk_ignorar_control)

        self.btn_iniciar_bloque = QPushButton("Iniciar nuevo bloque")
        self.btn_iniciar_bloque.clicked.connect(self._iniciar_bloque)
        form_prueba.addRow(self.btn_iniciar_bloque)

        self.lbl_bloque_activo = QLabel("(sin bloque activo)")
        self.lbl_bloque_activo.setWordWrap(True)
        form_prueba.addRow(self.lbl_bloque_activo)

        self.btn_validar_ahora = QPushButton("Validar ahora")
        self.btn_validar_ahora.setEnabled(False)
        self.btn_validar_ahora.clicked.connect(self._validar_ahora_formal)
        form_prueba.addRow(self.btn_validar_ahora)

        self.lbl_conteo_regresivo = QLabel("")
        self.lbl_conteo_regresivo.setAlignment(Qt.AlignCenter)
        self.lbl_conteo_regresivo.setStyleSheet("font-size: 28px; font-weight: bold; color: #ff8c00;")
        form_prueba.addRow(self.lbl_conteo_regresivo)

        self.btn_descartar = QPushButton("Descartar última repetición")
        self.btn_descartar.setEnabled(False)
        self.btn_descartar.clicked.connect(self._descartar_ultima)
        form_prueba.addRow(self.btn_descartar)

        self.btn_terminar_bloque = QPushButton("Terminar bloque (cambiar configuración)")
        self.btn_terminar_bloque.setEnabled(False)
        self.btn_terminar_bloque.clicked.connect(self._terminar_bloque)
        form_prueba.addRow(self.btn_terminar_bloque)

        columna_der.addWidget(self.grupo_prueba)

        self.grupo_produccion = QGroupBox("Estado (modo producción)")
        layout_produccion = QVBoxLayout(self.grupo_produccion)
        self.lbl_estado_produccion = QLabel("Esperando a alguien frente a la cámara...")
        self.lbl_estado_produccion.setWordWrap(True)
        self.lbl_estado_produccion.setStyleSheet("font-weight: bold; color: gray;")
        layout_produccion.addWidget(self.lbl_estado_produccion)
        columna_der.addWidget(self.grupo_produccion)
        self.grupo_produccion.hide()

        grupo_resultado = QGroupBox("Resultado del último intento")
        layout_resultado = QVBoxLayout(grupo_resultado)
        self.lbl_resultado = QLabel("(todavía no se registra ningún intento)")
        self.lbl_resultado.setWordWrap(True)
        layout_resultado.addWidget(self.lbl_resultado)
        columna_der.addWidget(grupo_resultado)

        self.lbl_aforo = QLabel("")
        self.lbl_aforo.setWordWrap(True)
        self.lbl_aforo.setStyleSheet("color: gray;")
        columna_der.addWidget(self.lbl_aforo)

        # Botón manual de estado_acceso.resetear_todo_el_estado() -- usar solo si
        # sabes con certeza que no hay nadie físicamente en ninguna zona.
        self.btn_resetear_estado = QPushButton("Resetear estado (esclusa 1 + aforo)")
        self.btn_resetear_estado.setStyleSheet("color: #8b0000;")
        self.btn_resetear_estado.clicked.connect(self._resetear_estado_compartido)
        columna_der.addWidget(self.btn_resetear_estado)

        columna_der.addStretch(1)

        self.btn_generar_reporte = QPushButton("Generar reporte Excel")
        self.btn_generar_reporte.setStyleSheet("padding: 8px; font-weight: bold;")
        self.btn_generar_reporte.clicked.connect(self._generar_reporte_excel)
        columna_der.addWidget(self.btn_generar_reporte)

        rutas_info = QLabel(
            f"Formal: {config.RUTA_CSV_EVENTOS_EPP}\nProducción: {RUTA_CSV_PRODUCCION_EPP}"
        )
        rutas_info.setWordWrap(True)
        rutas_info.setStyleSheet("color: gray; font-size: 10px;")
        columna_der.addWidget(rutas_info)

    # ---------- selector de modo ----------
    def _al_cambiar_modo(self):
        if self.radio_produccion.isChecked():
            self.grupo_prueba.hide()
            self.grupo_produccion.show()
            self._reactivar_espera_produccion()
        else:
            self.grupo_produccion.hide()
            self.grupo_prueba.show()

    # ---------- modo prueba formal: manejo de bloques ----------
    def _iniciar_bloque(self):
        direccion = self.combo_direccion.currentText()
        participante = self.entrada_participante.text().strip() or "(sin especificar)"
        escenario = (
            "control_no_autorizado" if direccion == "control_no_autorizado"
            else self.combo_escenario.currentText()
        )

        # Confirmación explícita antes de fijar el bloque (evita repeticiones mal
        # etiquetadas por dejar seleccionado el combo equivocado).
        resumen = (
            f"Dirección: {direccion}\n"
            f"Participante: {participante}\n"
            f"Escenario: {escenario}\n\n"
            "Este bloque queda FIJO con estos valores -- los combos se "
            "bloquean hasta que le des a \"Terminar bloque\". Revisa bien "
            "antes de confirmar."
        )
        respuesta = QMessageBox.question(
            self, "Confirmar nuevo bloque", resumen,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if respuesta != QMessageBox.Yes:
            return

        esclusa_csv = direccion
        self._bloque_actual = self.logger_formal.nuevo_bloque(
            esclusa=esclusa_csv, participante=participante, escenario=escenario
        )
        self.lbl_bloque_activo.setText(
            f"Bloque activo: {esclusa_csv} / {participante} / {escenario} — repetición {self._bloque_actual.repeticion_actual}"
        )
        self.lbl_bloque_activo.setStyleSheet(
            "font-size: 15px; font-weight: bold; color: white; "
            "background-color: #1a6b1a; padding: 8px; border-radius: 4px;"
        )
        self.btn_validar_ahora.setEnabled(True)
        self.btn_descartar.setEnabled(True)
        self.btn_terminar_bloque.setEnabled(True)
        # Bloquea los combos mientras el bloque esté activo -- cambiarlos requiere
        # pasar primero por "Terminar bloque", un paso deliberado.
        self.btn_iniciar_bloque.setEnabled(False)
        self.combo_direccion.setEnabled(False)
        self.entrada_participante.setEnabled(False)
        self.combo_escenario.setEnabled(False)
        self.estabilizador.reiniciar()

    def _terminar_bloque(self):
        self._bloque_actual = None
        self.lbl_bloque_activo.setText("(sin bloque activo)")
        self.lbl_bloque_activo.setStyleSheet("")
        self.btn_validar_ahora.setEnabled(False)
        self.btn_descartar.setEnabled(False)
        self.btn_terminar_bloque.setEnabled(False)
        self.btn_iniciar_bloque.setEnabled(True)
        self.combo_direccion.setEnabled(True)
        self.entrada_participante.setEnabled(True)
        self.combo_escenario.setEnabled(True)

    def _descartar_ultima(self):
        if self._bloque_actual is None:
            return
        self._bloque_actual.descartar_ultima(observaciones="descartado manualmente desde la interfaz")
        self.lbl_resultado.setText("Última repetición descartada (no se perdió del CSV, quedó con valido=False).")

    @staticmethod
    def _describir_cumplimiento(direccion, resultado_val):
        """Texto legible de qué prenda falta (ingreso) o sigue detectada (egreso),
        para pantalla y para la columna 'observaciones' del CSV."""
        if resultado_val.cumple_protocolo:
            return "EPP completo." if direccion == "ingreso" else "EPP retirado correctamente."
        if direccion == "ingreso":
            faltan = []
            if not resultado_val.mascarilla_detectada:
                faltan.append("mascarilla")
            if not resultado_val.bata_detectada:
                faltan.append("bata")
            if not resultado_val.guantes_completo:
                faltan.append(f"guantes ({resultado_val.num_guantes_detectados}/2 detectados)")
            return f"Falta: {', '.join(faltan)}."
        nombres = (
            ("mascarilla", resultado_val.mascarilla_detectada),
            ("bata", resultado_val.bata_detectada),
            ("guantes", resultado_val.guantes_detectada),
        )
        return f"Todavía detectado: {', '.join(n for n, det in nombres if det)}."

    # ---------- cuenta regresiva de "Validar ahora" ----------
    def _validar_ahora_formal(self):
        """Arranca la cuenta regresiva; al terminar, _tick_conteo_regresivo_formal
        llama a _ejecutar_validacion_formal con el fotograma MÁS RECIENTE."""
        if self._bloque_actual is None or self._ultimo_frame is None:
            QMessageBox.warning(self, "Falta algo", "Primero inicia un bloque y espera a que haya imagen de cámara.")
            return
        if self._conteo_regresivo_restante is not None:
            return

        # Marca la Habitación ocupada DESDE que arranca la cuenta regresiva (no
        # solo al terminar) -- para que un caso de control secuencial que
        # dependa de "esclusa 2 está en medio de una validación" se pueda
        # probar en Prueba formal igual que en Producción.
        direccion = self._bloque_actual.esclusa
        if not self.chk_ignorar_control.isChecked() and direccion in ("ingreso", "egreso"):
            motivo = "colocacion" if direccion == "ingreso" else "retiro"
            estado_acceso.marcar_ocupacion_en_curso(motivo)

        self.btn_validar_ahora.setEnabled(False)
        self.btn_descartar.setEnabled(False)
        self._conteo_regresivo_restante = CONTEO_REGRESIVO_VALIDAR_AHORA_S
        self._actualizar_label_conteo_regresivo()
        self._timer_conteo_regresivo.start(1000)

    def _actualizar_label_conteo_regresivo(self):
        self.lbl_conteo_regresivo.setText(f"Validando en {self._conteo_regresivo_restante}...")

    def _tick_conteo_regresivo_formal(self):
        self._conteo_regresivo_restante -= 1
        if self._conteo_regresivo_restante > 0:
            self._actualizar_label_conteo_regresivo()
            return

        self._timer_conteo_regresivo.stop()
        self._conteo_regresivo_restante = None
        self.lbl_conteo_regresivo.setText("")
        self.btn_validar_ahora.setEnabled(True)
        self.btn_descartar.setEnabled(True)
        self._ejecutar_validacion_formal()

    def _ejecutar_validacion_formal(self):
        direccion = self._bloque_actual.esclusa
        frame = self._ultimo_frame
        t0 = time.perf_counter()

        if direccion == "control_no_autorizado":
            resultado_presencia = estado_acceso.detectar_presencia_en_habitacion(
                ignorar_control_secuencial=self.chk_ignorar_control.isChecked()
            )
            tiempo_respuesta_s = time.perf_counter() - t0
            bloqueado_bien = resultado_presencia == "control_no_autorizado"
            if bloqueado_bien:
                self.esp32_esclusa2.denegar()
            else:
                self.esp32_esclusa2.abrir()
            resultado_txt = "rechazado" if bloqueado_bien else "aceptado"
            obs = f"detectar_presencia_en_habitacion() devolvió: {resultado_presencia!r}"
            advertencia = estado_acceso.obtener_advertencia_ambiguedad()
            if advertencia:
                obs += f" | {advertencia}"
            rep = self._bloque_actual.registrar(
                mascarilla_detectada=False, bata_detectada=False, guantes_detectada=False,
                cumple_protocolo=bloqueado_bien, tiempo_respuesta_s=tiempo_respuesta_s,
                resultado=resultado_txt, observaciones=obs,
            )
            self._mostrar_resultado_formal(resultado_txt, None, tiempo_respuesta_s, rep, obs)
            _guardar_captura_evidencia(
                frame, None,
                [
                    f"FORMAL / control_no_autorizado / {self._bloque_actual.participante} / rep {rep}",
                    f"RESULTADO: {resultado_txt.upper()}  |  {obs}",
                ],
                resultado_txt,
                nombre_archivo=f"control_no_autorizado_{self._bloque_actual.participante}_rep{rep}_{resultado_txt}",
                carpeta=_CARPETA_CAPTURAS_FORMAL,
            )
            return

        # "ingreso" / "egreso": dirección elegida por el investigador.
        detecciones = self.detector.detectar(frame)
        cajas_manos = self.detector_manos.detectar_cajas(frame) if self.detector_manos else None
        resultado_val = self.validador.validar(detecciones, direccion=direccion, cajas_manos=cajas_manos)
        tiempo_respuesta_s = time.perf_counter() - t0
        resultado_txt = "aceptado" if resultado_val.cumple_protocolo else "rechazado"

        cliente_esp32 = self.esp32_esclusa2 if direccion == "ingreso" else self.esp32_esclusa1
        if resultado_val.cumple_protocolo:
            cliente_esp32.abrir()
        else:
            cliente_esp32.denegar()

        detalle_obs = self._describir_cumplimiento(direccion, resultado_val)

        # Con "Ignorar control secuencial" desactivada, ingreso/egreso también
        # tocan el estado real -- igual que Producción -- para que un
        # control_no_autorizado posterior encuentre el estado correcto.
        if not self.chk_ignorar_control.isChecked():
            if direccion == "ingreso":
                # Consume cualquier token esclusa1_autorizado pendiente, sea
                # aceptado o rechazado el EPP -- si no, con
                # VERIFICAR_AUTORIZACION_PENDIENTE=True (Objetivo 1) se queda
                # bloqueando esclusa 1 para siempre.
                estado_acceso.reiniciar_autorizacion_esclusa1()
                if resultado_val.cumple_protocolo:
                    permitido, _motivo = estado_acceso.intentar_abrir_ingreso()
                    if not permitido:
                        detalle_obs += " [aviso: aforo de aislamiento lleno, no se actualizó el contador]"
            elif resultado_val.cumple_protocolo:
                estado_acceso.finalizar_retiro_y_egreso()

        guantes_clave_estab = "guantes_completo" if direccion == "ingreso" else "guantes"
        if not self.estabilizador.esta_estable(guantes_clave_estab):
            detalle_obs += " [aviso: detección de guantes venía inestable en los últimos fotogramas]"
        if resultado_val.num_guantes_descartados_por_anclaje > 0:
            detalle_obs += (
                f" [anclaje a manos: {resultado_val.num_guantes_descartados_por_anclaje} "
                "caja(s) de guantes descartada(s) por no coincidir con ninguna mano detectada]"
            )
        rep = self._bloque_actual.registrar(
            mascarilla_detectada=resultado_val.mascarilla_detectada,
            bata_detectada=resultado_val.bata_detectada,
            guantes_detectada=resultado_val.guantes_detectada,
            num_guantes_detectados=resultado_val.num_guantes_detectados,
            cumple_protocolo=resultado_val.cumple_protocolo,
            tiempo_respuesta_s=tiempo_respuesta_s,
            resultado=resultado_txt,
            observaciones=detalle_obs,
            num_objetos_detectados=len(detecciones),
            confianzas_fraccion=resultado_val.confianzas,
        )
        self._mostrar_resultado_formal(resultado_txt, resultado_val, tiempo_respuesta_s, rep, detalle_obs)
        self._mostrar_frame_anotado(frame, detecciones)
        _guardar_captura_evidencia(
            frame, detecciones,
            [
                f"FORMAL / {direccion} / {self._bloque_actual.participante} / {self._bloque_actual.escenario} / rep {rep}",
                f"RESULTADO: {resultado_txt.upper()}  |  {detalle_obs}",
                f"Mascarilla: {'si' if resultado_val.mascarilla_detectada else 'no'}  |  "
                f"Bata: {'si' if resultado_val.bata_detectada else 'no'}  |  "
                f"Guantes: {resultado_val.num_guantes_detectados}/2 ({'completo' if resultado_val.guantes_completo else 'incompleto'})  |  "
                f"Tiempo: {tiempo_respuesta_s * 1000:.0f} ms",
            ],
            resultado_txt,
            nombre_archivo=f"{direccion}_{self._bloque_actual.participante}_{self._bloque_actual.escenario}_rep{rep}_{resultado_txt}",
            carpeta=_CARPETA_CAPTURAS_FORMAL,
        )
        self.lbl_bloque_activo.setText(
            f"Bloque activo: {direccion} / {self._bloque_actual.participante} / {self._bloque_actual.escenario} "
            f"— repetición {self._bloque_actual.repeticion_actual}"
        )

    def _mostrar_resultado_formal(self, resultado_txt, resultado_val, tiempo_respuesta_s, rep, obs):
        color = "green" if resultado_txt == "aceptado" else "red"
        detalle = ""
        if resultado_val is not None:
            detalle = (
                f"Mascarilla: {'sí' if resultado_val.mascarilla_detectada else 'no'} | "
                f"Bata: {'sí' if resultado_val.bata_detectada else 'no'} | "
                f"Guantes: {resultado_val.num_guantes_detectados}/2\n"
            )
        self.lbl_resultado.setStyleSheet(f"color: {color};")
        self.lbl_resultado.setText(
            f"Resultado: {resultado_txt.upper()}\n{detalle}"
            f"Tiempo de respuesta: {tiempo_respuesta_s * 1000:.0f} ms\n"
            f"Repetición #{rep} guardada en el CSV.{(' ' + obs) if obs else ''}"
        )

    # ---------- loop de video ----------
    def _actualizar_frame(self):
        ok, frame = self.camara.leer()
        if not ok or frame is None:
            return
        self._ultimo_frame = frame
        texto_overlay = (
            f"VALIDANDO EN {self._conteo_regresivo_restante}..."
            if self._conteo_regresivo_restante is not None else None
        )
        self._mostrar_frame_anotado(frame, self._detecciones_en_vivo, texto_overlay_grande=texto_overlay)
        self._actualizar_aforo_label()

    def _actualizar_deteccion_en_vivo(self):
        """Corre el detector a tasa baja (INTERVALO_DETECCION_EN_VIVO_MS) y guarda
        el resultado para que _actualizar_frame lo dibuje. Corre en ambos modos."""
        if self._ultimo_frame is None:
            return
        self._detecciones_en_vivo = self.detector.detectar(self._ultimo_frame)

        # Alimenta el estabilizador. "guantes_completo" es una clave sintética,
        # no una clase de YOLO: se agrega cuando el conteo llega al mínimo exigido.
        clases_este_frame = {
            d["clase"] for d in self._detecciones_en_vivo
            if d.get("confianza", 0.0) >= config.YOLO_CONFIANZA_MIN
        }
        num_guantes_este_frame = sum(
            1 for d in self._detecciones_en_vivo
            if d["clase"] == "guantes" and d.get("confianza", 0.0) >= config.YOLO_CONFIANZA_MIN
        )
        if num_guantes_este_frame >= config.NUM_GUANTES_REQUERIDOS_INGRESO:
            clases_este_frame.add("guantes_completo")
        self.estabilizador.actualizar(clases_este_frame)

        if self._detecciones_en_vivo:
            resumen = ", ".join(
                f"{d['clase']} ({d['confianza'] * 100:.0f}%)" for d in self._detecciones_en_vivo
            )
            texto = f"Detección en vivo — {len(self._detecciones_en_vivo)} objeto(s): {resumen}"
        else:
            texto = "Detección en vivo — 0 objetos detectados."
        self.lbl_deteccion_en_vivo.setText(texto)

    def _mostrar_frame_anotado(self, frame_bgr, detecciones, texto_overlay_grande=None):
        frame = frame_bgr.copy()
        if detecciones:
            _dibujar_cajas_detecciones(frame, detecciones)

        if texto_overlay_grande:
            self._dibujar_overlay_texto_grande(frame, texto_overlay_grande)

        alto, ancho = frame.shape[:2]
        escala = ANCHO_VISTA_PREVIA / ancho
        frame_chico = cv2.resize(frame, (ANCHO_VISTA_PREVIA, int(alto * escala)))
        frame_rgb = cv2.cvtColor(frame_chico, cv2.COLOR_BGR2RGB)
        h, w, _ = frame_rgb.shape
        imagen_qt = QImage(frame_rgb.data, w, h, 3 * w, QImage.Format_RGB888)
        self.lbl_video.setPixmap(QPixmap.fromImage(imagen_qt))

    @staticmethod
    def _dibujar_overlay_texto_grande(frame, texto):
        """Texto grande centrado con fondo semitransparente -- usado para la
        cuenta regresiva de "Validar ahora", visible desde donde se para la persona."""
        alto, ancho = frame.shape[:2]
        escala = 4.0
        grosor = 10
        (ancho_texto, alto_texto), _ = cv2.getTextSize(
            texto, cv2.FONT_HERSHEY_SIMPLEX, escala, grosor
        )
        x = max(0, (ancho - ancho_texto) // 2)
        y = max(alto_texto, (alto + alto_texto) // 2)
        overlay = frame.copy()
        cv2.rectangle(
            overlay, (x - 20, y - alto_texto - 20), (x + ancho_texto + 20, y + 20),
            (0, 0, 0), -1,
        )
        cv2.addWeighted(overlay, 0.5, frame, 0.5, 0, dst=frame)
        cv2.putText(frame, texto, (x, y), cv2.FONT_HERSHEY_SIMPLEX, escala, (0, 220, 255), grosor)

    def _actualizar_aforo_label(self):
        aforo = estado_acceso.leer_estado_aforo()
        self.lbl_aforo.setText(
            f"Habitación ocupada: {aforo.get('habitacion_ocupada')} "
            f"({aforo.get('motivo_ocupacion') or '—'}) | "
            f"En aislamiento: {aforo.get('contador_en_aislamiento')}/{aforo.get('aforo_maximo_aislamiento')}"
        )

    def _resetear_estado_compartido(self):
        respuesta = QMessageBox.question(
            self, "Resetear estado compartido",
            "Esto va a limpiar TODO el estado compartido entre esclusa 1 y "
            "esclusa 2: habitación ocupada, contador de aislamiento, y "
            "cualquier autorización de esclusa 1 pendiente sin reclamar.\n\n"
            "Úsalo solo cuando sepas con certeza que no hay nadie físicamente "
            "en ninguna zona ahora mismo.\n\n¿Continuar?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if respuesta != QMessageBox.Yes:
            return
        estado_acceso.resetear_todo_el_estado()
        self._actualizar_aforo_label()
        QMessageBox.information(self, "Listo", "Estado compartido reseteado.")

    # ---------- modo producción: heurística de presencia por diferencia de fondo ----------
    def _detectar_presencia_y_centro(self, frame_bgr):
        """Devuelve (hay_presencia, centro, area_frac). Sin clase "persona" en el
        modelo, la presencia se infiere por diferencia contra un fondo acumulado
        (actualizado solo cuando no hay presencia, para no "aprender" a la persona)."""
        gris = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        gris = cv2.GaussianBlur(gris, (21, 21), 0)

        if self._fondo is None:
            self._fondo = gris.astype("float32")
            return False, None, 0.0

        fondo_u8 = cv2.convertScaleAbs(self._fondo)
        diferencia = cv2.absdiff(gris, fondo_u8)
        _, mascara = cv2.threshold(diferencia, UMBRAL_DIFERENCIA_FONDO, 255, cv2.THRESH_BINARY)
        mascara = cv2.dilate(mascara, None, iterations=2)
        contornos, _ = cv2.findContours(mascara, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        hay_presencia = False
        centro = None
        area_frac = 0.0
        if contornos:
            c = max(contornos, key=cv2.contourArea)
            area = cv2.contourArea(c)
            area_frame = gris.shape[0] * gris.shape[1]
            area_frac = area / area_frame
            if area_frac >= UMBRAL_AREA_PRESENCIA_FRAC:
                hay_presencia = True
                x, y, w, h = cv2.boundingRect(c)
                centro = (x + w / 2, y + h / 2)

        if not hay_presencia:
            cv2.accumulateWeighted(gris, self._fondo, TASA_ADAPTACION_FONDO)

        return hay_presencia, centro, area_frac

    def _reactivar_espera_produccion(self):
        """Vuelve a 'esperando a alguien' y limpia todo el estado de dwell/espera."""
        self._esperando_resultado_produccion = False
        self._bloquear_hasta_que_salga = False
        self._cooldown_hasta = None
        self._limite_espera_salida = None
        self._dwell_inicio = None
        self._dwell_centro_ref = None
        self.estabilizador.reiniciar()
        self.lbl_estado_produccion.setStyleSheet("font-weight: bold; color: gray;")
        self.lbl_estado_produccion.setText("Esperando a alguien frente a la cámara...")

    def _tick_produccion(self):
        if not self.radio_produccion.isChecked():
            return
        if self._ultimo_frame is None:
            return

        if self._esperando_resultado_produccion:
            if self._bloquear_hasta_que_salga:
                hay_presencia, _centro, area_frac = self._detectar_presencia_y_centro(self._ultimo_frame)
                if not hay_presencia:
                    self._reactivar_espera_produccion()
                    return
                if self._limite_espera_salida and time.monotonic() >= self._limite_espera_salida:
                    self._reactivar_espera_produccion()
                    return
                self.lbl_estado_produccion.setText(
                    self.lbl_estado_produccion.text().split("\n[diag:")[0]
                    + f"\n[diag: área detectada {area_frac * 100:.1f}% "
                    f"(umbral {UMBRAL_AREA_PRESENCIA_FRAC * 100:.0f}%)]"
                )
                return
            else:
                if time.monotonic() >= self._cooldown_hasta:
                    self._reactivar_espera_produccion()
                else:
                    self.lbl_estado_produccion.setStyleSheet("font-weight: bold; color: orange;")
                    self.lbl_estado_produccion.setText(
                        self.lbl_estado_produccion.text().split("\n\n[")[0]
                        + f"\n\n[Corrígete — se vuelve a validar en {self._cooldown_hasta - time.monotonic():.0f}s]"
                    )
                return

        hay_presencia, centro, area_frac = self._detectar_presencia_y_centro(self._ultimo_frame)
        if not hay_presencia or centro is None:
            self._dwell_inicio = None
            self._dwell_centro_ref = None
            self.lbl_estado_produccion.setStyleSheet("font-weight: bold; color: gray;")
            self.lbl_estado_produccion.setText("Esperando a alguien frente a la cámara...")
            return

        if self._dwell_inicio is None:
            self._dwell_inicio = time.monotonic()
            self._dwell_centro_ref = centro
        else:
            dx = centro[0] - self._dwell_centro_ref[0]
            dy = centro[1] - self._dwell_centro_ref[1]
            if (dx * dx + dy * dy) ** 0.5 > DWELL_TOLERANCIA_PX:
                self._dwell_inicio = time.monotonic()
                self._dwell_centro_ref = centro

        transcurrido = time.monotonic() - self._dwell_inicio
        if transcurrido < DWELL_SEGUNDOS_PARA_VALIDAR:
            self.lbl_estado_produccion.setStyleSheet("font-weight: bold; color: blue;")
            self.lbl_estado_produccion.setText(
                f"Detectando presencia... permanece quieto ({transcurrido:.0f}/{DWELL_SEGUNDOS_PARA_VALIDAR:.0f}s)"
            )
            return

        self._esperando_resultado_produccion = True
        self._dwell_inicio = None
        self._dwell_centro_ref = None
        self._procesar_evento_automatico()

    def _procesar_evento_automatico(self):
        """Disparado tras el dwell. A diferencia de Prueba formal, aquí la
        dirección la decide detectar_presencia_en_habitacion() a partir del
        estado real, no el investigador."""
        frame = self._ultimo_frame
        if frame is None:
            self._esperando_resultado_produccion = False
            return

        t0 = time.perf_counter()
        aforo_antes = estado_acceso.leer_estado_aforo()
        resultado_presencia = estado_acceso.detectar_presencia_en_habitacion(ignorar_control_secuencial=False)
        advertencia_ambiguedad = estado_acceso.obtener_advertencia_ambiguedad()

        if resultado_presencia == "control_no_autorizado":
            self._bloquear_hasta_que_salga = True
            self._limite_espera_salida = time.monotonic() + TIMEOUT_ESPERA_SALIDA_S
            self.esp32_esclusa2.denegar()
            tiempo_respuesta_s = time.perf_counter() - t0
            self.lbl_estado_produccion.setStyleSheet("font-weight: bold; color: red;")
            self.lbl_estado_produccion.setText("Acceso no autorizado detectado. Aléjate de la cámara.")
            bloque = self.logger_produccion.nuevo_bloque(
                esclusa="control_no_autorizado", participante="(automatico)", escenario="produccion"
            )
            bloque.registrar(
                mascarilla_detectada=False, bata_detectada=False, guantes_detectada=False,
                cumple_protocolo=False, tiempo_respuesta_s=tiempo_respuesta_s,
                resultado="rechazado", observaciones="control_no_autorizado (modo producción)",
            )
            momento = datetime.now()
            _guardar_captura_evidencia(
                frame, None,
                [
                    "PRODUCCIÓN / control_no_autorizado",
                    f"RESULTADO: RECHAZADO  |  {momento.strftime('%Y-%m-%d %H:%M:%S')}",
                ],
                "rechazado",
                nombre_archivo=f"control_no_autorizado_{momento:%Y%m%d_%H%M%S_%f}",
                carpeta=_CARPETA_CAPTURAS_PRODUCCION,
            )
            return

        direccion = "ingreso" if resultado_presencia == "colocacion" else "egreso"

        if direccion == "egreso" and not (
            aforo_antes.get("habitacion_ocupada") and aforo_antes.get("motivo_ocupacion") == "retiro"
        ):
            # Ciclo de retiro NUEVO (no una continuación del mismo) -- reinicia la
            # confirmación de "se vio EPP puesto" para esta persona.
            self._retiro_epp_confirmado = False

        detecciones = self.detector.detectar(frame)
        cajas_manos = self.detector_manos.detectar_cajas(frame) if self.detector_manos else None
        resultado_val = self.validador.validar(detecciones, direccion=direccion, cajas_manos=cajas_manos)
        tiempo_respuesta_s = time.perf_counter() - t0

        if direccion == "egreso" and (
            resultado_val.mascarilla_detectada or resultado_val.bata_detectada or resultado_val.guantes_detectada
        ):
            self._retiro_epp_confirmado = True

        bloque = self.logger_produccion.nuevo_bloque(
            esclusa=direccion, participante="(automatico)", escenario="produccion"
        )

        if direccion == "ingreso":
            if resultado_val.cumple_protocolo:
                permitido, _motivo = estado_acceso.intentar_abrir_ingreso()
                if permitido:
                    self.esp32_esclusa2.abrir()
                    mensaje = "EPP completo. Puedes pasar al Baño."
                    color = "green"
                    resultado_txt = "aceptado"
                    self._bloquear_hasta_que_salga = True
                    self._limite_espera_salida = time.monotonic() + TIMEOUT_ESPERA_SALIDA_S
                else:
                    self.esp32_esclusa2.denegar()
                    mensaje = "Zona de aislamiento llena. Espera a que alguien salga."
                    color = "red"
                    resultado_txt = "rechazado"
                    self._bloquear_hasta_que_salga = True
                    self._limite_espera_salida = time.monotonic() + TIMEOUT_ESPERA_SALIDA_S
            else:
                self.esp32_esclusa2.denegar()
                mensaje = self._describir_cumplimiento(direccion, resultado_val) + " Complétalo e inténtalo de nuevo."
                if not self.estabilizador.esta_estable("guantes_completo"):
                    mensaje += " [detección de guantes venía inestable]"
                color = "red"
                resultado_txt = "rechazado"
                self._bloquear_hasta_que_salga = False
                self._cooldown_hasta = time.monotonic() + REINTENTO_SEGUNDOS_TRAS_RECHAZO_EPP
        else:  # egreso
            if resultado_val.cumple_protocolo and not self._retiro_epp_confirmado:
                # Cero detecciones, pero en este ciclo nunca se vio a la persona con
                # EPP puesto -- probable disparo falso de la heurística de presencia
                # (cuadro vacío, sombra, movimiento sin persona real). No se cierra
                # el egreso: se trata igual que un EPP incompleto, reintenta solo.
                self.esp32_esclusa1.denegar()
                mensaje = "No se confirma una persona retirándose el EPP (cuadro posiblemente vacío). Reintentando..."
                color = "orange"
                resultado_txt = "rechazado"
                self._bloquear_hasta_que_salga = False
                self._cooldown_hasta = time.monotonic() + REINTENTO_SEGUNDOS_TRAS_RECHAZO_EPP
            elif resultado_val.cumple_protocolo:
                estado_acceso.finalizar_retiro_y_egreso()
                self.esp32_esclusa1.abrir()
                mensaje = "EPP retirado correctamente. Puedes salir."
                color = "green"
                resultado_txt = "aceptado"
                self._bloquear_hasta_que_salga = True
                self._limite_espera_salida = time.monotonic() + TIMEOUT_ESPERA_SALIDA_S
            else:
                self.esp32_esclusa1.denegar()
                mensaje = self._describir_cumplimiento(direccion, resultado_val) + " Termina de retirarlo."
                if not self.estabilizador.esta_estable("guantes"):
                    mensaje += " [detección de guantes venía inestable]"
                color = "red"
                resultado_txt = "rechazado"
                self._bloquear_hasta_que_salga = False
                self._cooldown_hasta = time.monotonic() + REINTENTO_SEGUNDOS_TRAS_RECHAZO_EPP

        if resultado_val.num_guantes_descartados_por_anclaje > 0:
            mensaje += (
                f" [anclaje a manos: {resultado_val.num_guantes_descartados_por_anclaje} "
                "caja(s) de guantes descartada(s) por no coincidir con ninguna mano detectada]"
            )
        if advertencia_ambiguedad:
            mensaje += f" [{advertencia_ambiguedad}]"

        bloque.registrar(
            mascarilla_detectada=resultado_val.mascarilla_detectada,
            bata_detectada=resultado_val.bata_detectada,
            guantes_detectada=resultado_val.guantes_detectada,
            num_guantes_detectados=resultado_val.num_guantes_detectados,
            cumple_protocolo=resultado_val.cumple_protocolo,
            tiempo_respuesta_s=tiempo_respuesta_s,
            resultado=resultado_txt,
            observaciones=mensaje,
            num_objetos_detectados=len(detecciones),
            confianzas_fraccion=resultado_val.confianzas,
        )
        momento = datetime.now()
        _guardar_captura_evidencia(
            frame, detecciones,
            [
                f"PRODUCCIÓN / {direccion}",
                f"RESULTADO: {resultado_txt.upper()}  |  {momento.strftime('%Y-%m-%d %H:%M:%S')}",
                f"Mascarilla: {'si' if resultado_val.mascarilla_detectada else 'no'}  |  "
                f"Bata: {'si' if resultado_val.bata_detectada else 'no'}  |  "
                f"Guantes: {resultado_val.num_guantes_detectados}/2 ({'completo' if resultado_val.guantes_completo else 'incompleto'})  |  "
                f"Tiempo: {tiempo_respuesta_s * 1000:.0f} ms",
            ],
            resultado_txt,
            nombre_archivo=f"{direccion}_{momento:%Y%m%d_%H%M%S_%f}_{resultado_txt}",
            carpeta=_CARPETA_CAPTURAS_PRODUCCION,
        )

        if not self._bloquear_hasta_que_salga:
            mensaje = mensaje + f"\n\n[Corrígete — se vuelve a validar en {REINTENTO_SEGUNDOS_TRAS_RECHAZO_EPP:.0f}s]"
        self.lbl_estado_produccion.setStyleSheet(f"font-weight: bold; color: {color};")
        self.lbl_estado_produccion.setText(mensaje)
        self._mostrar_frame_anotado(frame, detecciones)

    # ---------- cierre ----------
    def _generar_reporte_excel(self):
        """Genera el reporte a partir del CSV FORMAL acumulado -- nunca el de producción."""
        if not os.path.exists(config.RUTA_CSV_EVENTOS_EPP):
            QMessageBox.warning(
                self, "Sin datos todavía",
                "Todavía no hay ningún evento registrado en el CSV formal -- "
                "registra al menos una repetición con \"Validar ahora\" antes "
                "de generar el reporte.",
            )
            return
        try:
            ruta_reporte = generar_reporte(config.RUTA_CSV_EVENTOS_EPP)
        except ValueError as e:
            QMessageBox.warning(self, "No se pudo generar el reporte todavía", str(e))
            return
        except Exception as e:
            QMessageBox.critical(
                self, "Error al generar el reporte",
                f"No se pudo generar el reporte Excel:\n\n{e}",
            )
            return

        respuesta = QMessageBox.question(
            self, "Reporte generado",
            f"Reporte Excel generado correctamente en:\n{ruta_reporte}\n\n¿Abrir la carpeta ahora?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if respuesta == QMessageBox.Yes:
            carpeta = os.path.dirname(os.path.abspath(ruta_reporte))
            try:
                if sys.platform == "win32":
                    os.startfile(carpeta)
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", carpeta])
                else:
                    subprocess.Popen(["xdg-open", carpeta])
            except Exception:
                pass

    def closeEvent(self, event):
        self.camara.liberar()
        if self.detector_manos:
            self.detector_manos.cerrar()
        super().closeEvent(event)


# ---------- punto de entrada ----------
if __name__ == "__main__":
    app = QApplication(sys.argv)
    ventana = VentanaEPP()
    ventana.show()
    sys.exit(app.exec())
