"""
Interfaz gráfica de enrolamiento de participantes autorizados - Objetivo 1 (Esclusa 1).

Uso:
    1. Completa ID/código y Nombre completo.
    2. Párate frente a la cámara, de frente y con buena iluminación.
    3. Pulsa "Capturar foto" varias veces (mínimo en config.py), variando
       levemente el ángulo/expresión entre cada captura.
    4. Pulsa "Guardar registro".

Requiere el modelo de detección en models/ (ver INSTRUCCIONES_ENTORNO.md) y
las librerías de requirements.txt (Python 3.12, dlib, face_recognition).
"""

import tkinter as tk
from tkinter import ttk, messagebox

import cv2
from PIL import Image, ImageTk

import config
import db_rostros
from face_engine import MotorFacial, ModeloNoEncontrado, NUM_JITTERS_ENROLAMIENTO


class AppEnrolamiento:
    """Ventana de enrolamiento de participantes."""

    # ---------- inicialización ----------
    def __init__(self, root):
        self.root = root
        self.root.title("Enrolamiento de participantes autorizados - Esclusa 1")
        self.root.geometry("980x600")
        self.root.protocol("WM_DELETE_WINDOW", self._al_cerrar)

        self.embeddings_capturados = []  # embeddings de la sesión de enrolamiento en curso
        self.ultima_caja_detectada = None
        self.ultimo_frame = None

        try:
            self.motor = MotorFacial(
                config.RUTA_MODELO_DETECCION,
                confianza_min=config.CONFIANZA_MIN_DETECCION,
            )
        except ModeloNoEncontrado as e:
            messagebox.showerror("Falta un modelo", str(e))
            self.motor = None

        # En Windows, si la apertura por defecto de la cámara es lenta o falla,
        # probar: cv2.VideoCapture(config.INDICE_CAMARA, cv2.CAP_DSHOW)
        self.captura = cv2.VideoCapture(config.INDICE_CAMARA)
        if not self.captura.isOpened():
            messagebox.showerror("Cámara", f"No se pudo abrir la cámara (índice {config.INDICE_CAMARA}).")

        self._construir_interfaz()
        self._refrescar_lista_participantes()
        self._actualizar_frame()

    # ---------- construcción de la interfaz ----------
    def _construir_interfaz(self):
        """Arma los widgets de la ventana."""
        marco_izq = ttk.Frame(self.root, padding=10)
        marco_izq.pack(side="left", fill="both", expand=True)

        self.lbl_video = ttk.Label(marco_izq)
        self.lbl_video.pack()

        self.lbl_estado = ttk.Label(marco_izq, text="Iniciando cámara...", foreground="blue")
        self.lbl_estado.pack(pady=(8, 0))

        marco_form = ttk.LabelFrame(marco_izq, text="Datos del participante", padding=10)
        marco_form.pack(fill="x", pady=10)

        ttk.Label(marco_form, text="ID / código:").grid(row=0, column=0, sticky="w")
        self.var_id = tk.StringVar()
        ttk.Entry(marco_form, textvariable=self.var_id, width=20).grid(row=0, column=1, sticky="w", padx=5)

        ttk.Label(marco_form, text="Nombre completo:").grid(row=1, column=0, sticky="w")
        self.var_nombre = tk.StringVar()
        ttk.Entry(marco_form, textvariable=self.var_nombre, width=35).grid(row=1, column=1, sticky="w", padx=5)

        marco_botones = ttk.Frame(marco_izq)
        marco_botones.pack(fill="x", pady=5)

        self.btn_capturar = ttk.Button(marco_botones, text="Capturar foto", command=self._capturar_foto)
        self.btn_capturar.pack(side="left", padx=(0, 5))

        self.btn_limpiar = ttk.Button(marco_botones, text="Limpiar capturas", command=self._limpiar_capturas)
        self.btn_limpiar.pack(side="left", padx=5)

        self.btn_guardar = ttk.Button(marco_botones, text="Guardar registro", command=self._guardar_registro)
        self.btn_guardar.pack(side="left", padx=5)

        self.lbl_contador = ttk.Label(marco_izq, text=self._texto_contador())
        self.lbl_contador.pack(pady=(4, 0))

        # ---------- panel derecho: lista de participantes ----------
        marco_der = ttk.Frame(self.root, padding=10)
        marco_der.pack(side="right", fill="both", expand=True)

        ttk.Label(marco_der, text="Participantes autorizados registrados", font=("", 10, "bold")).pack(anchor="w")

        columnas = ("id", "nombre", "fecha", "n_fotos")
        self.tabla = ttk.Treeview(marco_der, columns=columnas, show="headings", height=15)
        for col, txt, ancho in [
            ("id", "ID", 60),
            ("nombre", "Nombre", 180),
            ("fecha", "Enrolado", 140),
            ("n_fotos", "Fotos", 50),
        ]:
            self.tabla.heading(col, text=txt)
            self.tabla.column(col, width=ancho)
        self.tabla.pack(fill="both", expand=True, pady=5)

        ttk.Button(marco_der, text="Eliminar seleccionado", command=self._eliminar_seleccionado).pack(anchor="e")

    def _texto_contador(self):
        """Texto del contador de fotos."""
        return (
            f"Fotos capturadas: {len(self.embeddings_capturados)} "
            f"(mínimo {config.MIN_FOTOS_ENROLAMIENTO}, máximo {config.MAX_FOTOS_ENROLAMIENTO})"
        )

    # ---------- loop de video ----------
    def _actualizar_frame(self):
        """Lee y muestra un fotograma de la cámara."""
        if self.captura is not None and self.captura.isOpened():
            ok, frame = self.captura.read()
            if ok:
                frame = cv2.flip(frame, 1)  # efecto espejo, más natural para el usuario
                self.ultimo_frame = frame.copy()

                if self.motor is not None:
                    self.ultima_caja_detectada = self.motor.detectar_rostro_principal(frame)
                    if self.ultima_caja_detectada is not None:
                        x, y, w, h, conf = self.ultima_caja_detectada
                        cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 200, 0), 2)
                        cv2.putText(
                            frame, f"{conf:.2f}", (x, max(0, y - 8)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 0), 2,
                        )
                        self.lbl_estado.config(text="Rostro detectado", foreground="green")
                    else:
                        self.lbl_estado.config(text="No se detecta ningún rostro", foreground="red")

                frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                imagen = Image.fromarray(frame_rgb)
                foto = ImageTk.PhotoImage(image=imagen)
                self.lbl_video.imgtk = foto  # referencia obligatoria: si no, Tkinter la recolecta como basura
                self.lbl_video.configure(image=foto)

        self.root.after(30, self._actualizar_frame)

    # ---------- acciones ----------
    def _capturar_foto(self):
        """Captura una foto y extrae su embedding."""
        if self.motor is None or self.ultimo_frame is None:
            return
        if self.ultima_caja_detectada is None:
            messagebox.showwarning("Sin rostro", "No se detecta ningún rostro en el encuadre.")
            return
        if len(self.embeddings_capturados) >= config.MAX_FOTOS_ENROLAMIENTO:
            messagebox.showinfo(
                "Límite alcanzado", f"Ya capturaste el máximo de {config.MAX_FOTOS_ENROLAMIENTO} fotos."
            )
            return

        # En enrolamiento sí conviene subir num_jitters (más preciso, más lento):
        # el tiempo de respuesta aquí no es una métrica formal del plan, a
        # diferencia del reconocimiento en vivo (reconocimiento.py).
        embedding = self.motor.extraer_embedding(
            self.ultimo_frame, self.ultima_caja_detectada, num_jitters=NUM_JITTERS_ENROLAMIENTO
        )
        if embedding is None:
            messagebox.showwarning("Error de recorte", "No se pudo recortar el rostro, intenta de nuevo.")
            return

        self.embeddings_capturados.append(embedding)
        self.lbl_contador.config(text=self._texto_contador())

    def _limpiar_capturas(self):
        """Descarta las fotos de esta sesión."""
        self.embeddings_capturados = []
        self.lbl_contador.config(text=self._texto_contador())

    def _guardar_registro(self):
        """Guarda al participante enrolado."""
        id_participante = self.var_id.get().strip()
        nombre = self.var_nombre.get().strip()

        if not id_participante or not nombre:
            messagebox.showwarning("Datos incompletos", "Completa el ID y el nombre del participante.")
            return
        if len(self.embeddings_capturados) < config.MIN_FOTOS_ENROLAMIENTO:
            messagebox.showwarning(
                "Faltan fotos",
                f"Captura al menos {config.MIN_FOTOS_ENROLAMIENTO} fotos antes de guardar "
                f"(llevas {len(self.embeddings_capturados)}).",
            )
            return

        db_rostros.agregar_o_reemplazar_participante(id_participante, nombre, self.embeddings_capturados)
        messagebox.showinfo("Guardado", f"Participante '{nombre}' ({id_participante}) enrolado correctamente.")

        self.var_id.set("")
        self.var_nombre.set("")
        self._limpiar_capturas()
        self._refrescar_lista_participantes()

    def _eliminar_seleccionado(self):
        """Borra al participante seleccionado."""
        seleccion = self.tabla.selection()
        if not seleccion:
            return
        id_participante = self.tabla.item(seleccion[0], "values")[0]
        if messagebox.askyesno("Confirmar", f"¿Eliminar al participante '{id_participante}'?"):
            db_rostros.eliminar_participante(id_participante)
            self._refrescar_lista_participantes()

    def _refrescar_lista_participantes(self):
        """Refresca la tabla de participantes."""
        for fila in self.tabla.get_children():
            self.tabla.delete(fila)
        for p in db_rostros.cargar_participantes():
            self.tabla.insert(
                "", "end",
                values=(p["id"], p["nombre"], p["fecha_enrolamiento"], len(p["embeddings"])),
            )

    def _al_cerrar(self):
        """Libera la cámara al cerrar."""
        if self.captura is not None:
            self.captura.release()
        if self.motor is not None:
            self.motor.cerrar()
        self.root.destroy()


# ---------- punto de entrada ----------
if __name__ == "__main__":
    raiz = tk.Tk()
    app = AppEnrolamiento(raiz)
    raiz.mainloop()
