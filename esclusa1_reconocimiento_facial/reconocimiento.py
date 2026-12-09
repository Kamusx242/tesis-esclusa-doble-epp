"""
Interfaz de reconocimiento facial en tiempo real - Objetivo 1 (Esclusa 1).

Vista de cámara en vivo + panel de condiciones de prueba (participante,
iluminación, distancia, repetición). Al presionar "Registrar intento":
  1. mide el tiempo de reconocimiento sobre el frame actual,
  2. decide aceptado/rechazado contra los rostros enrolados,
  3. envía la orden al ESP32 (o la simula si no está conectado),
  4. si fue aceptado, espera el cierre confirmado de la puerta y actualiza
     estado_acceso.json para la esclusa 2,
  5. registra una fila en ficha_registro_esclusa1.csv.

Reconocimiento: MediaPipe (detección) + face_recognition/dlib (embedding,
distancia euclidiana, umbral en config.UMBRAL_DISTANCIA_FACIAL).

Dos modos (radio button):
  - "Prueba formal": registro manual, con panel de condiciones, para las
    130 pruebas formales.
  - "Producción": reconocimiento automático tras DWELL_SEGUNDOS_PARA_VALIDAR
    segundos de presencia estable; registra en un CSV separado
    (RUTA_CSV_PRODUCCION). En este modo el control secuencial de esclusa 2
    siempre está activo.
"""

import collections
import csv
import os
import subprocess
import sys
import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk, messagebox

import cv2
from PIL import Image, ImageTk

import config
import db_rostros
import estado_acceso
import logger_csv
from esp32_client import ClienteESP32, EsperaCierrePuerta
from face_engine import MotorFacial, ModeloNoEncontrado
from generar_reporte_excel import generar_reporte
from liveness_engine import MotorLiveness, ModeloLivenessNoEncontrado

OPCION_NO_AUTORIZADO = "No autorizado (persona externa)"

TEXTO_MEDIO_EN_VIVO = "Persona en vivo"
TEXTO_MEDIO_FOTO_PANTALLA = "Foto o pantalla"
_MAPA_MEDIO_PRESENTACION = {
    TEXTO_MEDIO_EN_VIVO: logger_csv.MEDIO_EN_VIVO,
    TEXTO_MEDIO_FOTO_PANTALLA: logger_csv.MEDIO_FOTO_PANTALLA,
}

# ---------- Modo producción ----------
DWELL_SEGUNDOS_PARA_VALIDAR = 10.0
DWELL_TOLERANCIA_PX = 40

RUTA_CSV_PRODUCCION = os.path.join(
    os.path.dirname(config.RUTA_CSV_EVENTOS), "eventos_produccion_esclusa1.csv"
)

# ---------- Capturas de evidencia fotográfica ----------
_CARPETA_CAPTURAS_FORMAL = os.path.join(config.CARPETA_CAPTURAS, "formal")
_CARPETA_CAPTURAS_PRODUCCION = os.path.join(config.CARPETA_CAPTURAS, "produccion")


# ---------- utilidades de captura de evidencia ----------
def _dibujar_overlay_resultado(frame_bgr, lineas, color_texto, caja_rostro=None):
    """Dibuja el recuadro y la banda de texto sobre el frame."""
    frame = frame_bgr.copy()
    if caja_rostro is not None:
        x, y, w, h, _conf = caja_rostro
        cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 255), 2)
    alto_banner = 24 * (len(lineas) + 1)
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (frame.shape[1], alto_banner), (0, 0, 0), -1)
    frame = cv2.addWeighted(overlay, 0.55, frame, 0.45, 0)
    for i, linea in enumerate(lineas):
        cv2.putText(frame, linea, (8, 22 + i * 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color_texto, 2)
    return frame


def _guardar_captura_evidencia(frame_bgr, lineas, resultado_sistema, nombre_archivo, carpeta, caja_rostro=None):
    """Guarda la foto de evidencia con el overlay de resultado."""
    if frame_bgr is None:
        return None
    color = (0, 200, 0) if resultado_sistema == "aceptado" else (0, 0, 220)
    frame_anotado = _dibujar_overlay_resultado(frame_bgr, lineas, color, caja_rostro=caja_rostro)
    os.makedirs(carpeta, exist_ok=True)
    ruta = os.path.join(carpeta, f"{nombre_archivo}.jpg")
    cv2.imwrite(ruta, frame_anotado)
    return ruta


class AppReconocimiento:
    """Ventana principal de esclusa 1."""

    # ---------- inicialización ----------
    def __init__(self, root):
        self.root = root
        self.root.title("Reconocimiento facial - Esclusa 1")
        self.root.geometry("1000x650")
        self.root.protocol("WM_DELETE_WINDOW", self._al_cerrar)

        self.ultimo_frame = None
        self.ultima_caja_detectada = None
        self.eventos_registrados_sesion = 0
        self._espera_cierre = None
        self._puerta_en_espera = False

        self._dwell_inicio = None
        self._dwell_centro_referencia = None
        self._esperando_resultado_produccion = False

        try:
            self.motor = MotorFacial(
                config.RUTA_MODELO_DETECCION,
                confianza_min=config.CONFIANZA_MIN_DETECCION,
            )
        except ModeloNoEncontrado as e:
            messagebox.showerror("Falta un modelo", str(e))
            self.motor = None

        self.motor_liveness = None
        self.buffer_frames_liveness = None
        if config.LIVENESS_HABILITADO:
            try:
                self.motor_liveness = MotorLiveness(config.RUTA_MODELO_LANDMARKER)
                self.buffer_frames_liveness = collections.deque(maxlen=config.LIVENESS_FRAMES_VENTANA)
            except ModeloLivenessNoEncontrado as e:
                messagebox.showwarning(
                    "Prueba de vida no disponible",
                    f"{e}\n\nSe continúa sin prueba de vida.",
                )

        self.cliente_esp32 = ClienteESP32()

        self.captura = cv2.VideoCapture(config.INDICE_CAMARA)
        if not self.captura.isOpened():
            messagebox.showerror("Cámara", f"No se pudo abrir la cámara (índice {config.INDICE_CAMARA}).")

        self._construir_interfaz()
        self._refrescar_participantes()
        self._actualizar_frame()
        self._poll_estado_esclusa2()

    # ---------- construcción de la interfaz ----------
    def _construir_interfaz(self):
        """Arma los widgets de la ventana."""
        marco_izq = ttk.Frame(self.root, padding=10)
        marco_izq.pack(side="left", fill="both", expand=True)

        self.lbl_video = ttk.Label(marco_izq)
        self.lbl_video.pack()

        self.lbl_estado_deteccion = ttk.Label(marco_izq, text="Iniciando cámara...", foreground="blue")
        self.lbl_estado_deteccion.pack(pady=(8, 0))

        if config.LIVENESS_HABILITADO:
            texto_liveness = (
                "Prueba de vida (exploratorio): activa"
                if self.motor_liveness is not None
                else "Prueba de vida: activada en config.py pero no disponible"
            )
            ttk.Label(marco_izq, text=texto_liveness, foreground="purple", wraplength=460).pack(pady=(4, 0))

        marco_der = ttk.Frame(self.root, padding=10)
        marco_der.pack(side="right", fill="both", expand=True)

        marco_modo = ttk.LabelFrame(marco_der, text="Modo de operación", padding=10)
        marco_modo.pack(fill="x", pady=(0, 10))
        self.var_modo = tk.StringVar(value="prueba")
        ttk.Radiobutton(
            marco_modo, text="Prueba formal (manual — para las 130 pruebas)",
            variable=self.var_modo, value="prueba", command=self._al_cambiar_modo,
        ).pack(anchor="w")
        ttk.Radiobutton(
            marco_modo, text="Producción (automático — sin clics)",
            variable=self.var_modo, value="produccion", command=self._al_cambiar_modo,
        ).pack(anchor="w")

        self.marco_cond = ttk.LabelFrame(marco_der, text="Condiciones de la prueba actual", padding=10)
        self.marco_cond.pack(fill="x")
        marco_cond = self.marco_cond

        ttk.Label(marco_cond, text="Persona que se presenta:").grid(row=0, column=0, sticky="w", pady=2)
        self.var_persona = tk.StringVar()
        self.combo_persona = ttk.Combobox(marco_cond, textvariable=self.var_persona, state="readonly", width=30)
        self.combo_persona.grid(row=0, column=1, sticky="w", padx=5)
        ttk.Button(marco_cond, text="Refrescar lista", command=self._refrescar_participantes).grid(
            row=0, column=2, padx=5
        )

        ttk.Label(marco_cond, text="Iluminación:").grid(row=1, column=0, sticky="w", pady=2)
        self.var_iluminacion = tk.StringVar()
        self.combo_iluminacion = ttk.Combobox(
            marco_cond, textvariable=self.var_iluminacion, state="readonly",
            values=["", "Buena", "Baja"], width=28,
        )
        self.combo_iluminacion.grid(row=1, column=1, sticky="w", padx=5)

        ttk.Label(marco_cond, text="Lux medido:").grid(row=2, column=0, sticky="w", pady=2)
        self.var_lux = tk.StringVar()
        ttk.Entry(marco_cond, textvariable=self.var_lux, width=12).grid(row=2, column=1, sticky="w", padx=5)
        ttk.Label(
            marco_cond,
            text=f"(ref.: Buena ≥ {config.LUX_UMBRAL_BUENA_MIN} | Baja ≤ {config.LUX_UMBRAL_BAJA_MAX})",
            foreground="gray",
        ).grid(row=2, column=2, sticky="w", padx=2)

        ttk.Label(marco_cond, text="Distancia:").grid(row=3, column=0, sticky="w", pady=2)
        self.var_distancia = tk.StringVar()
        self.combo_distancia = ttk.Combobox(
            marco_cond, textvariable=self.var_distancia, state="readonly",
            values=["", "Dentro de rango (1.5-2.5m)", "Fuera de rango"], width=28,
        )
        self.combo_distancia.grid(row=3, column=1, sticky="w", padx=5)
        self.combo_distancia.bind("<<ComboboxSelected>>", self._al_elegir_distancia)

        ttk.Label(marco_cond, text="Distancia medida (m):").grid(row=4, column=0, sticky="w", pady=2)
        self.var_distancia_m = tk.StringVar()
        ttk.Entry(marco_cond, textvariable=self.var_distancia_m, width=12).grid(row=4, column=1, sticky="w", padx=5)

        ttk.Label(marco_cond, text="Medio de presentación:").grid(row=5, column=0, sticky="w", pady=2)
        self.var_medio_presentacion = tk.StringVar(value=TEXTO_MEDIO_EN_VIVO)
        ttk.Combobox(
            marco_cond, textvariable=self.var_medio_presentacion, state="readonly",
            values=[TEXTO_MEDIO_EN_VIVO, TEXTO_MEDIO_FOTO_PANTALLA], width=28,
        ).grid(row=5, column=1, sticky="w", padx=5)

        ttk.Label(marco_cond, text="Repetición #:").grid(row=6, column=0, sticky="w", pady=2)
        self.var_repeticion = tk.StringVar()
        ttk.Entry(marco_cond, textvariable=self.var_repeticion, width=10).grid(row=6, column=1, sticky="w", padx=5)

        ttk.Label(marco_cond, text="Observaciones:").grid(row=7, column=0, sticky="w", pady=2)
        self.var_observaciones = tk.StringVar()
        ttk.Entry(marco_cond, textvariable=self.var_observaciones, width=30).grid(row=7, column=1, sticky="w", padx=5)

        self.lbl_aviso_esclusa2 = ttk.Label(
            marco_der, text="", foreground="darkorange", wraplength=320,
            font=("TkDefaultFont", 9, "bold"),
        )
        self.lbl_aviso_esclusa2.pack(fill="x", pady=(0, 4))

        self.btn_registrar = ttk.Button(
            marco_der, text="Registrar intento", command=self._registrar_intento
        )
        self.btn_registrar.pack(fill="x", pady=10, ipady=8)

        self.marco_produccion = ttk.LabelFrame(marco_der, text="Estado (modo producción)", padding=10)
        self.lbl_estado_produccion = ttk.Label(
            self.marco_produccion,
            text="Esperando a alguien frente a la cámara...",
            foreground="gray", wraplength=320,
            font=("TkDefaultFont", 10, "bold"),
        )
        self.lbl_estado_produccion.pack(anchor="w")

        marco_resultado = ttk.LabelFrame(marco_der, text="Resultado del último intento", padding=10)
        marco_resultado.pack(fill="x", pady=5)
        self.lbl_resultado = ttk.Label(marco_resultado, text="(todavía no se registra ningún intento)", wraplength=320)
        self.lbl_resultado.pack(anchor="w")

        self.lbl_contador_sesion = ttk.Label(marco_der, text="Eventos registrados en esta sesión: 0")
        self.lbl_contador_sesion.pack(pady=(10, 0))

        ttk.Button(
            marco_der, text="Generar reporte Excel", command=self._generar_reporte_excel
        ).pack(fill="x", pady=(14, 0), ipady=6)

        ttk.Label(
            marco_der,
            text=f"Archivo de registro:\n{config.RUTA_CSV_EVENTOS}",
            wraplength=320, foreground="gray",
        ).pack(pady=(20, 0), anchor="w")

    # ---------- selector de modo ----------
    def _al_cambiar_modo(self):
        """Alterna entre modo Prueba formal y Producción."""
        if self.var_modo.get() == "produccion":
            self.marco_cond.pack_forget()
            self.btn_registrar.pack_forget()
            self.marco_produccion.pack(fill="x", pady=(0, 10))
            self._dwell_inicio = None
            self._dwell_centro_referencia = None
            self._esperando_resultado_produccion = False
            self.lbl_estado_produccion.config(
                text="Esperando a alguien frente a la cámara...", foreground="gray"
            )
            self._actualizar_dwell_y_posible_intento()
        else:
            self.marco_produccion.pack_forget()
            self.marco_cond.pack(fill="x")
            self.btn_registrar.pack(fill="x", pady=10, ipady=8)

    def _al_elegir_distancia(self, _evento=None):
        """Autocompleta la distancia medida según el rango elegido."""
        seleccion = self.var_distancia.get()
        if seleccion.startswith("Dentro de rango"):
            self.var_distancia_m.set(str(config.DISTANCIA_DENTRO_RANGO_M))
        elif seleccion == "Fuera de rango":
            self.var_distancia_m.set(str(config.DISTANCIA_FUERA_RANGO_M))

    @staticmethod
    def _a_float_o_none(texto):
        """Convierte texto a float."""
        texto = (texto or "").strip()
        if not texto:
            return None, False
        try:
            return float(texto.replace(",", ".")), False
        except ValueError:
            return None, True

    def _generar_reporte_excel(self):
        """Genera el reporte Excel."""
        if not os.path.exists(config.RUTA_CSV_EVENTOS):
            messagebox.showwarning(
                "Sin datos todavía",
                "Todavía no hay ningún evento registrado en el CSV — registra al menos "
                "un intento con 'Registrar intento' antes de generar el reporte.",
            )
            return
        try:
            ruta_reporte = generar_reporte(config.RUTA_CSV_EVENTOS)
        except ValueError as e:
            messagebox.showwarning("Sin datos todavía", str(e))
            return
        except Exception as e:
            messagebox.showerror(
                "Error al generar el reporte",
                f"No se pudo generar el reporte Excel:\n\n{e}",
            )
            return

        if messagebox.askyesno(
            "Reporte generado",
            f"Reporte Excel generado correctamente en:\n{ruta_reporte}\n\n¿Abrir la carpeta ahora?",
        ):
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

    # ---------- datos ----------
    def _refrescar_participantes(self):
        """Refresca la lista de participantes."""
        self.participantes = db_rostros.cargar_participantes()
        nombres = [p["nombre"] for p in self.participantes] + [OPCION_NO_AUTORIZADO]
        self.combo_persona["values"] = nombres
        if nombres and not self.var_persona.get():
            self.var_persona.set(nombres[0])

    # ---------- loop de video ----------
    def _actualizar_frame(self):
        """Lee y muestra un fotograma de la cámara."""
        if self.captura is not None and self.captura.isOpened():
            ok, frame = self.captura.read()
            if ok:
                frame = cv2.flip(frame, 1)
                self.ultimo_frame = frame.copy()

                if self.buffer_frames_liveness is not None:
                    self.buffer_frames_liveness.append(self.ultimo_frame)

                if self.motor is not None:
                    self.ultima_caja_detectada = self.motor.detectar_rostro_principal(frame)
                    if self.ultima_caja_detectada is not None:
                        x, y, w, h, conf = self.ultima_caja_detectada
                        cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 200, 0), 2)
                        self.lbl_estado_deteccion.config(text="Rostro detectado", foreground="green")
                    else:
                        self.lbl_estado_deteccion.config(text="No se detecta ningún rostro", foreground="red")

                frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                imagen = Image.fromarray(frame_rgb)
                foto = ImageTk.PhotoImage(image=imagen)
                self.lbl_video.imgtk = foto
                self.lbl_video.configure(image=foto)

        self.root.after(30, self._actualizar_frame)

    # ---------- registrar un intento ----------
    def _registrar_intento(self):
        """Registra un intento (modo Prueba formal)."""
        if self.motor is None or self.ultimo_frame is None:
            return
        if self.ultima_caja_detectada is None:
            messagebox.showwarning("Sin rostro", "No se detecta ningún rostro en el encuadre. No se registró nada.")
            return

        persona_seleccionada = self.var_persona.get()
        if not persona_seleccionada:
            messagebox.showwarning("Falta dato", "Selecciona quién se está presentando.")
            return

        self.participantes = db_rostros.cargar_participantes()

        es_autorizado = persona_seleccionada != OPCION_NO_AUTORIZADO
        if es_autorizado:
            coincidencias = [p for p in self.participantes if p["nombre"] == persona_seleccionada]
            participante_id_esperado = coincidencias[0]["id"] if coincidencias else persona_seleccionada
        else:
            participante_id_esperado = "INTRUSO"

        lux_medido, lux_invalido = self._a_float_o_none(self.var_lux.get())
        distancia_metros_medida, distancia_invalida = self._a_float_o_none(self.var_distancia_m.get())
        if lux_invalido or distancia_invalida:
            campos_malos = []
            if lux_invalido:
                campos_malos.append(f"'Lux medido' ({self.var_lux.get()!r})")
            if distancia_invalida:
                campos_malos.append(f"'Distancia medida (m)' ({self.var_distancia_m.get()!r})")
            if not messagebox.askyesno(
                "Valor numérico inválido",
                "No se pudo interpretar como número: " + " y ".join(campos_malos) + ".\n\n"
                "¿Continuar y registrar el intento con ese campo vacío?",
            ):
                return

        t0 = time.perf_counter()
        embedding = self.motor.extraer_embedding(self.ultimo_frame, self.ultima_caja_detectada)
        if embedding is None:
            messagebox.showwarning("Error de recorte", "No se pudo recortar el rostro, intenta de nuevo.")
            return
        id_identificado, nombre_identificado, distancia = self.motor.identificar(
            embedding, self.participantes, config.UMBRAL_DISTANCIA_FACIAL
        )
        tiempo_respuesta_ms = (time.perf_counter() - t0) * 1000

        resultado_sistema = "aceptado" if id_identificado is not None else "rechazado"

        observaciones = self.var_observaciones.get().strip()
        if resultado_sistema == "aceptado" and id_identificado != participante_id_esperado:
            observaciones = (
                f"{observaciones} | ATENCIÓN: el sistema aceptó identificando a "
                f"'{nombre_identificado}' en vez de a quien se esperaba."
            ).strip(" |")

        prueba_de_vida = None
        if self.motor_liveness is not None and self.buffer_frames_liveness:
            prueba_de_vida, _ears = self.motor_liveness.detectar_parpadeo_en_buffer(
                list(self.buffer_frames_liveness),
                umbral=config.LIVENESS_EAR_UMBRAL_PARPADEO,
                frames_consecutivos_min=config.LIVENESS_EAR_FRAMES_CONSECUTIVOS_MIN,
                min_frames_validos=config.LIVENESS_MIN_FRAMES_VALIDOS,
            )
            if prueba_de_vida is None:
                observaciones = f"{observaciones} | Prueba de vida: no evaluada (pocos frames válidos)".strip(" |")
            elif prueba_de_vida is False:
                observaciones = (
                    f"{observaciones} | Prueba de vida: NO se detectó parpadeo "
                    "(posible foto/pantalla -- solo informativo, no afecta el resultado)"
                ).strip(" |")
                if config.LIVENESS_BLOQUEA_ACCESO and resultado_sistema == "aceptado":
                    resultado_sistema = "rechazado"
                    observaciones = f"{observaciones} | Acceso denegado por falla en prueba de vida.".strip(" |")

        # --- bloqueo por esclusa 2 (Objetivo 2/3) -- Prueba formal usa el valor
        # de config.VERIFICAR_AUTORIZACION_PENDIENTE que tengas puesto en ese momento.
        rechazado_por_control_secuencial = False
        motivo_bloqueo = ""
        if resultado_sistema == "aceptado":
            bloqueado, motivo_bloqueo = estado_acceso.bloqueo_esclusa2()
            if bloqueado:
                resultado_sistema = "rechazado"
                rechazado_por_control_secuencial = True
                observaciones = f"{observaciones} | Acceso denegado: {motivo_bloqueo}".strip(" |")

        if resultado_sistema == "aceptado":
            resp = self.cliente_esp32.abrir()
        else:
            resp = self.cliente_esp32.denegar()

        if resp.simulado:
            observaciones = f"{observaciones} | {resp.detalle}".strip(" |")

        repeticion = self.var_repeticion.get().strip() or None
        medio_presentacion = _MAPA_MEDIO_PRESENTACION.get(
            self.var_medio_presentacion.get(), logger_csv.MEDIO_EN_VIVO
        )
        fila = logger_csv.registrar_evento(
            participante_id=participante_id_esperado,
            es_autorizado=es_autorizado,
            resultado_sistema=resultado_sistema,
            distancia_score=distancia,
            tiempo_respuesta_ms=tiempo_respuesta_ms,
            medio_presentacion=medio_presentacion,
            condicion_iluminacion=self.var_iluminacion.get() or None,
            lux_medido=lux_medido,
            condicion_distancia=self.var_distancia.get() or None,
            distancia_metros_medida=distancia_metros_medida,
            repeticion=repeticion,
            prueba_de_vida=prueba_de_vida,
            observaciones=observaciones,
        )

        self.eventos_registrados_sesion += 1
        self.lbl_contador_sesion.config(text=f"Eventos registrados en esta sesión: {self.eventos_registrados_sesion}")

        ruta_captura = _guardar_captura_evidencia(
            self.ultimo_frame,
            lineas=[
                f"EVENTO #{fila['evento_id']}  -  RESULTADO: {resultado_sistema.upper()}",
                f"Esperado: {persona_seleccionada}  |  Identificado: {nombre_identificado or '(ninguno)'}",
                f"Coincide con lo esperado: {'Si' if fila['coincide_con_esperado'] else 'No'}  |  "
                f"Distancia: {distancia:.3f} (umbral {config.UMBRAL_DISTANCIA_FACIAL})",
                f"Tiempo: {tiempo_respuesta_ms:.0f} ms  |  {fila['timestamp']}",
            ],
            resultado_sistema=resultado_sistema,
            nombre_archivo=f"evento_{fila['evento_id']:04d}_{resultado_sistema}",
            carpeta=_CARPETA_CAPTURAS_FORMAL,
            caja_rostro=self.ultima_caja_detectada,
        )

        texto_liveness = ""
        if prueba_de_vida is not None:
            texto_liveness = f"\nPrueba de vida (exploratoria): {'parpadeo detectado' if prueba_de_vida else 'sin parpadeo'}"

        texto_condiciones_medidas = (
            f"\nLux medido: {lux_medido if lux_medido is not None else '(sin dato)'}"
            f" | Distancia medida: {distancia_metros_medida if distancia_metros_medida is not None else '(sin dato)'} m"
        )

        color = "green" if resultado_sistema == "aceptado" else "red"
        aviso_control_secuencial = (
            f"⚠ RECHAZADO POR CONTROL SECUENCIAL (no por el rostro): {motivo_bloqueo}\n"
            if rechazado_por_control_secuencial else ""
        )
        self.lbl_resultado.config(
            text=(
                f"{aviso_control_secuencial}"
                f"Resultado: {resultado_sistema.upper()}\n"
                f"Distancia: {distancia:.3f} (umbral {config.UMBRAL_DISTANCIA_FACIAL}, se acepta si distancia <= umbral)\n"
                f"Tiempo de reconocimiento: {tiempo_respuesta_ms:.0f} ms\n"
                f"Coincide con lo esperado: {'Sí' if fila['coincide_con_esperado'] else 'No'}"
                f"{texto_condiciones_medidas}"
                f"{texto_liveness}\n"
                f"Evento #{fila['evento_id']} guardado en el CSV."
                + (f"\nCaptura: {os.path.basename(ruta_captura)}" if ruta_captura else "")
            ),
            foreground=("orange" if rechazado_por_control_secuencial else color),
        )

        if resultado_sistema == "aceptado":
            self._espera_cierre = EsperaCierrePuerta(self.cliente_esp32)
            self._espera_cierre.iniciar()
            self._puerta_en_espera = True
            self.btn_registrar.config(state="disabled")
            self.root.after(300, self._verificar_cierre_puerta, id_identificado)

    # ---------- confirmación de cierre de puerta (ambos modos) ----------
    def _verificar_cierre_puerta(self, id_identificado):
        """Espera a que el ESP32 confirme la puerta cerrada."""
        terminado, estado = self._espera_cierre.verificar()
        if not terminado:
            self.root.after(500, self._verificar_cierre_puerta, id_identificado)
            return

        estado_acceso.marcar_autorizado(id_identificado, puerta_confirmada_cerrada=estado.puerta_cerrada)
        self._puerta_en_espera = False
        bloqueado, _motivo = estado_acceso.bloqueo_esclusa2()
        self.btn_registrar.config(state="disabled" if bloqueado else "normal")

    # ---------- aviso de esclusa 2 (Objetivo 2/3) ----------
    def _poll_estado_esclusa2(self):
        """Revisa cada 1s si esclusa 2 está ocupada/llena y actualiza el aviso."""
        bloqueado, motivo = estado_acceso.bloqueo_esclusa2()
        self.lbl_aviso_esclusa2.config(text=motivo)
        if not self._puerta_en_espera:
            self.btn_registrar.config(state="disabled" if bloqueado else "normal")
        self.root.after(1000, self._poll_estado_esclusa2)

    # ---------- modo producción (automático) ----------
    def _actualizar_dwell_y_posible_intento(self):
        """Mide el tiempo de permanencia y dispara el reconocimiento automático."""
        if self.var_modo.get() != "produccion":
            return

        if self._esperando_resultado_produccion:
            if self.ultima_caja_detectada is None:
                self._esperando_resultado_produccion = False
                self.lbl_estado_produccion.config(
                    text="Esperando a alguien frente a la cámara...", foreground="gray"
                )
            self.root.after(300, self._actualizar_dwell_y_posible_intento)
            return

        if self.ultima_caja_detectada is None:
            self._dwell_inicio = None
            self._dwell_centro_referencia = None
            self.lbl_estado_produccion.config(
                text="Esperando a alguien frente a la cámara...", foreground="gray"
            )
            self.root.after(300, self._actualizar_dwell_y_posible_intento)
            return

        x, y, w, h, _conf = self.ultima_caja_detectada
        centro_actual = (x + w / 2, y + h / 2)

        if self._dwell_inicio is None or self._dwell_centro_referencia is None:
            self._dwell_inicio = time.monotonic()
            self._dwell_centro_referencia = centro_actual
        else:
            dx = centro_actual[0] - self._dwell_centro_referencia[0]
            dy = centro_actual[1] - self._dwell_centro_referencia[1]
            if (dx * dx + dy * dy) ** 0.5 > DWELL_TOLERANCIA_PX:
                self._dwell_inicio = time.monotonic()
                self._dwell_centro_referencia = centro_actual

        transcurrido = time.monotonic() - self._dwell_inicio
        if transcurrido < DWELL_SEGUNDOS_PARA_VALIDAR:
            self.lbl_estado_produccion.config(
                text=(
                    "Detectando... permanece quieto frente a la cámara "
                    f"({transcurrido:.0f}/{DWELL_SEGUNDOS_PARA_VALIDAR:.0f}s)"
                ),
                foreground="blue",
            )
            self.root.after(300, self._actualizar_dwell_y_posible_intento)
            return

        self._esperando_resultado_produccion = True
        self._dwell_inicio = None
        self._dwell_centro_referencia = None
        self._intentar_reconocimiento_automatico()
        self.root.after(300, self._actualizar_dwell_y_posible_intento)

    def _intentar_reconocimiento_automatico(self):
        """Registra un intento (modo Producción)."""
        if self.motor is None or self.ultimo_frame is None or self.ultima_caja_detectada is None:
            self._esperando_resultado_produccion = False
            return

        self.participantes = db_rostros.cargar_participantes()

        t0 = time.perf_counter()
        embedding = self.motor.extraer_embedding(self.ultimo_frame, self.ultima_caja_detectada)
        if embedding is None:
            self._esperando_resultado_produccion = False
            return
        id_identificado, nombre_identificado, distancia = self.motor.identificar(
            embedding, self.participantes, config.UMBRAL_DISTANCIA_FACIAL
        )
        tiempo_respuesta_ms = (time.perf_counter() - t0) * 1000

        resultado_sistema = "aceptado" if id_identificado is not None else "rechazado"
        observaciones = ""

        # Producción fuerza el control secuencial completo (ignora config.py).
        motivo_bloqueo = ""
        if resultado_sistema == "aceptado":
            bloqueado, motivo_bloqueo = estado_acceso.bloqueo_esclusa2(verificar_autorizacion_pendiente=True)
            if bloqueado:
                resultado_sistema = "rechazado"
                observaciones = f"Acceso denegado: {motivo_bloqueo}"

        if resultado_sistema == "aceptado":
            resp = self.cliente_esp32.abrir()
        else:
            resp = self.cliente_esp32.denegar()
        if resp.simulado:
            observaciones = f"{observaciones} | {resp.detalle}".strip(" |")

        momento = datetime.now()
        self._registrar_evento_produccion(
            resultado_sistema=resultado_sistema,
            id_identificado=id_identificado,
            nombre_identificado=nombre_identificado,
            distancia=distancia,
            tiempo_respuesta_ms=tiempo_respuesta_ms,
            observaciones=observaciones,
            momento=momento,
        )

        _guardar_captura_evidencia(
            self.ultimo_frame,
            lineas=[
                f"PRODUCCIÓN  -  RESULTADO: {resultado_sistema.upper()}",
                f"Identificado: {nombre_identificado or '(no reconocido)'}",
                f"Tiempo: {tiempo_respuesta_ms:.0f} ms  |  {momento.strftime('%Y-%m-%d %H:%M:%S')}",
            ],
            resultado_sistema=resultado_sistema,
            nombre_archivo=f"{momento:%Y%m%d_%H%M%S_%f}_{resultado_sistema}",
            carpeta=_CARPETA_CAPTURAS_PRODUCCION,
            caja_rostro=self.ultima_caja_detectada,
        )

        if resultado_sistema == "aceptado":
            self.lbl_estado_produccion.config(
                text=f"Acceso autorizado — {nombre_identificado}. Puedes pasar.",
                foreground="green",
            )
            self._espera_cierre = EsperaCierrePuerta(self.cliente_esp32)
            self._espera_cierre.iniciar()
            self._puerta_en_espera = True
            self.root.after(300, self._verificar_cierre_puerta, id_identificado)
        else:
            motivo = motivo_bloqueo or "no se reconoce tu rostro"
            self.lbl_estado_produccion.config(
                text=f"Acceso denegado ({motivo}). Por favor retírate.",
                foreground="red",
            )

    def _registrar_evento_produccion(
        self, resultado_sistema, id_identificado, nombre_identificado,
        distancia, tiempo_respuesta_ms, observaciones, momento=None,
    ):
        """Log del modo producción, en un CSV SEPARADO del de las pruebas
        formales -- no reusa logger_csv.py, cuyo esquema es para la prueba
        formal (condiciones, participante esperado, etc.)."""
        momento = momento or datetime.now()
        existe = os.path.exists(RUTA_CSV_PRODUCCION)
        os.makedirs(os.path.dirname(RUTA_CSV_PRODUCCION), exist_ok=True)
        with open(RUTA_CSV_PRODUCCION, "a", newline="", encoding="utf-8") as f:
            escritor = csv.writer(f)
            if not existe:
                escritor.writerow([
                    "timestamp", "resultado_sistema", "id_identificado", "nombre_identificado",
                    "distancia_score", "tiempo_respuesta_ms", "observaciones",
                ])
            escritor.writerow([
                momento.isoformat(timespec="seconds"),
                resultado_sistema,
                id_identificado or "",
                nombre_identificado or "",
                f"{distancia:.4f}" if distancia is not None else "",
                f"{tiempo_respuesta_ms:.1f}",
                observaciones,
            ])

    # ---------- cierre ----------
    def _al_cerrar(self):
        if self.captura is not None:
            self.captura.release()
        if self.motor is not None:
            self.motor.cerrar()
        if self.motor_liveness is not None:
            self.motor_liveness.cerrar()
        self.root.destroy()


# ---------- punto de entrada ----------
if __name__ == "__main__":
    raiz = tk.Tk()
    app = AppReconocimiento(raiz)
    raiz.mainloop()
