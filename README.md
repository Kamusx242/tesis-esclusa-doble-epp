# Prototipo de sistema inteligente de control de acceso mediante esclusa doble con reconocimiento facial y detección de EPP médicos

Código fuente del prototipo desarrollado para la tesis de Luigi Morales Salinas:
*"Prototipo de sistema inteligente de control de acceso mediante esclusa doble
con reconocimiento facial y detección de equipos de protección personal
médicos para cumplimiento de protocolo de acceso"*.

Las fichas de registro (CSV), el Excel de indicadores y gráficos, y el
registro fotográfico completo de las 130 pruebas formales están en un
repositorio aparte (evidencias, no código) — ver enlace en el ANEXO C de la
tesis.

## Estructura del repositorio

```
esclusa1_reconocimiento_facial/   Objetivo específico 1 — reconocimiento facial
esclusa2_deteccion_epp/          Objetivos específicos 2 y 3 — colocación y retiro de EPP
analisis_y_dataset/              Scripts de preparación/balanceo del dataset de EPP (no forman
                                  parte del sistema en vivo; se usaron una sola vez antes del
                                  entrenamiento del modelo YOLOv11)
firmware_esp32/                  Firmware compartido por ambas esclusas (Arduino/ESP32)
estado_compartido/               Carpeta donde los dos proyectos intercambian estado en tiempo
                                  de ejecución (los .json se generan solos, no se versionan)
```

`esclusa1_reconocimiento_facial/` y `esclusa2_deteccion_epp/` son dos
proyectos Python independientes (cada uno con su propio entorno virtual y su
propio `requirements.txt`), porque así se ejecutaron durante las pruebas: dos
laptops/procesos distintos que se coordinan mediante los archivos JSON de
`estado_compartido/`.

Dentro de cada carpeta de esclusa se incluyen, además de los módulos del
sistema en vivo, el generador de reporte Excel y el script de cálculo de
indicadores correspondiente (`generar_reporte_excel*.py`,
`indicadores_dimension*.py`), porque el propio sistema los importa en tiempo
de ejecución (botón "Generar reporte Excel" de cada interfaz) — no son
opcionales para que el código corra.

## esclusa1_reconocimiento_facial/ — Objetivo específico 1

Autenticación por reconocimiento facial (OpenCV + MediaPipe + face_recognition/
dlib) antes de permitir el acceso a la zona de colocación de EPP.

### Requisitos

- Python 3.12 (`mediapipe` no soporta 3.13 en la versión usada aquí).
- **Visual Studio Build Tools** (workload "Desarrollo para escritorio con
  C++") y **CMake** (con "Add CMake to system PATH") — `dlib` compila desde
  código fuente y los necesita.

```bash
cd esclusa1_reconocimiento_facial
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt
```

No instalar `opencv-python` por separado: `mediapipe` ya trae
`opencv-contrib-python`, y ambos paquetes chocan si coexisten.

### Modelos necesarios

`face_recognition` descarga sus propios pesos automáticamente (paquete
`face_recognition_models`). Para la detección (MediaPipe BlazeFace
full-range), descargar y guardar como `models/blaze_face_full_range.tflite`:

```
https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_full_range/float16/latest/blaze_face_full_range.tflite
```

### Liveness (parpadeo) — módulo opcional, fuera del alcance del plan

`liveness_engine.py` implementa una prueba de vida exploratoria (detección de
parpadeo). **Está desactivada por defecto** (`config.LIVENESS_HABILITADO =
False`) y no participa en ningún indicador de la Dimensión 1 — el plan de
tesis declara explícitamente que no se implementa liveness/anti-spoofing. Se
incluye en el repositorio por transparencia (el módulo existe y se probó de
forma exploratoria), no porque se haya usado en las pruebas formales. Para
activarlo manualmente hay que descargar `face_landmarker.task` (ver encabezado
del archivo) y cambiar la bandera en `config.py`.

### Ejecución

```bash
python enrolamiento_gui.py     # una sola vez, para enrolar a los participantes autorizados
python reconocimiento.py       # reconocimiento en tiempo real
```

Sin un ESP32 conectado, `reconocimiento.py` funciona en modo simulado.

## esclusa2_deteccion_epp/ — Objetivos específicos 2 y 3

Validación en tiempo real, con YOLOv11 (Ultralytics), de la colocación
correcta de EPP (mascarilla, bata, guantes) en el ingreso, y de su retiro
correcto en la salida, sobre el stream RTSP de una cámara IP.

### Requisitos

```bash
cd esclusa2_deteccion_epp
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

`ultralytics` instala PyTorch automáticamente. Las pruebas se ejecutaron con
una build de PyTorch con soporte de GPU NVIDIA/CUDA (`torch==2.11.0+cu128`);
sin GPU, la instalación por defecto de `pip install ultralytics` usa CPU y el
sistema funciona igual, solo más lento. Para instalar la build con CUDA sigue
las instrucciones oficiales de https://pytorch.org/get-started/locally/ antes
de instalar `ultralytics`.

### Modelo entrenado

Coloca el modelo YOLOv11 entrenado (`best.pt`) en `models/`. El dataset de
entrenamiento (3 fuentes de Roboflow Universe, con licencia CC BY 4.0 — ver
ANEXO B de la tesis) y los pesos entrenados no se incluyen en este
repositorio por su tamaño; están documentados en el Capítulo III de la tesis.

### Credenciales de la cámara IP

La URL RTSP real (con usuario/contraseña) **nunca va en `config.py`**. Copia
`.env.example` (en la raíz del repositorio) como `.env` y pon ahí tus
credenciales reales:

```
EPP_RTSP_URL=rtsp://tu_usuario:tu_password@IP_DE_TU_CAMARA:554/live/ch00_0
```

`.env` está en `.gitignore`; nunca se sube a git.

### Ejecución

```bash
python interfaz_epp.py
```

Sin un ESP32 conectado, funciona en modo simulado.

## analisis_y_dataset/

Scripts usados una sola vez, antes de entrenar el modelo YOLOv11, para
combinar y balancear las 3 fuentes del dataset y verificar visualmente las
clases anotadas. No se ejecutan como parte del sistema en vivo. Usan el mismo
entorno que `esclusa2_deteccion_epp/` (ver su `requirements.txt`) más lo
listado en `analisis_y_dataset/requirements.txt`.

## firmware_esp32/

Firmware compartido por los dos microcontroladores ESP32 (uno por esclusa):
control de un servomotor (p. ej. MG90S), lectura del estado y comunicación
HTTP con la laptop correspondiente.

- Arduino IDE con el paquete de placas **esp32** (Espressif) desde el Boards
  Manager.
- Librería **ArduinoJson** (7.x).
- Librería **ESP32Servo** (no la librería "Servo" estándar de Arduino).
- Cambia `SSID_WIFI` y `PASSWORD_WIFI` por los de tu propia red (los valores
  del archivo son un placeholder de prueba, no una red real).
- Alimenta el servo con una fuente externa de 5V (GND compartido con el
  ESP32), no desde el pin 5V del propio ESP32.

## Alcance y limitaciones

Este prototipo no implementa liveness detection ni anti-spoofing como parte
de su alcance declarado (ver nota sobre `liveness_engine.py` arriba), y no
evalúa el estado físico, calidad ni colocación detallada de cada EPP — solo
su presencia/ausencia visible. Ver el Capítulo III de la tesis para el
detalle completo de diseño, y el Capítulo IV para los resultados medidos
sobre 130 eventos de prueba controlados.
