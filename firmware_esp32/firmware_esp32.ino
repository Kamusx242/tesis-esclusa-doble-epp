/* Firmware ESP32 - Esclusa 1 (reconocimiento facial) */

#include <WiFi.h>
#include <WebServer.h>
#include <ArduinoJson.h>
#include <ESP32Servo.h>

// ---------- CONFIGURACION A AJUSTAR ----------
const char *SSID_WIFI = "PRUEBA";
const char *PASSWORD_WIFI = "PRUEBA123";

// ---------- PINES ----------
const int PIN_SERVO = 26;         // señal PWM del servomotor
const int PIN_LED_VERDE = 18;
const int PIN_LED_ROJO = 19;
const int PIN_BUZZER = 21;
const int SERVO_ANGULO_CERRADO = 0;
const int SERVO_ANGULO_ABIERTO = 90;

const unsigned long DURACION_APERTURA_DEFAULT_MS = 3000;
const unsigned long DURACION_BUZZER_DENEGADO_MS = 1000;

WebServer servidor(80);
Servo servoPuerta;

bool puertaEstaCerrada = true;

// ---------- utilidades ----------
void enviarJson(int codigoHttp, JsonDocument &doc) {
  String salida;
  serializeJson(doc, salida);
  servidor.send(codigoHttp, "application/json", salida);
}

// ---------- handlers ----------
void manejarAbrir() {
  unsigned long duracionMs = DURACION_APERTURA_DEFAULT_MS;

  if (servidor.hasArg("plain")) {
    JsonDocument entrada;
    DeserializationError err = deserializeJson(entrada, servidor.arg("plain"));
    if (!err && entrada["duracion_ms"].is<unsigned long>()) {
      duracionMs = entrada["duracion_ms"].as<unsigned long>();
    }
  }

  digitalWrite(PIN_LED_VERDE, HIGH);
  digitalWrite(PIN_LED_ROJO, LOW);

  servoPuerta.write(SERVO_ANGULO_ABIERTO);
  puertaEstaCerrada = false;
  delay(duracionMs);
  servoPuerta.write(SERVO_ANGULO_CERRADO);
  puertaEstaCerrada = true;

  digitalWrite(PIN_LED_VERDE, LOW);

  JsonDocument respuesta;
  respuesta["status"] = "ok";
  respuesta["evento"] = "apertura_iniciada";
  enviarJson(200, respuesta);
}

void manejarDenegar() {
  digitalWrite(PIN_LED_ROJO, HIGH);
  digitalWrite(PIN_BUZZER, HIGH);
  delay(DURACION_BUZZER_DENEGADO_MS);
  digitalWrite(PIN_BUZZER, LOW);
  digitalWrite(PIN_LED_ROJO, LOW);

  JsonDocument respuesta;
  respuesta["status"] = "ok";
  respuesta["evento"] = "acceso_denegado";
  enviarJson(200, respuesta);
}

void manejarEstado() {
  JsonDocument respuesta;
  respuesta["puerta"] = puertaEstaCerrada ? "cerrada" : "abierta";
  respuesta["angulo_servo"] = puertaEstaCerrada ? SERVO_ANGULO_CERRADO : SERVO_ANGULO_ABIERTO;
  respuesta["uptime_ms"] = millis();
  enviarJson(200, respuesta);
}

void manejarNoEncontrado() {
  JsonDocument respuesta;
  respuesta["status"] = "error";
  respuesta["detalle"] = "ruta no encontrada";
  enviarJson(404, respuesta);
}

// ---------- setup / loop ----------
void setup() {
  Serial.begin(115200);

  pinMode(PIN_LED_VERDE, OUTPUT);
  pinMode(PIN_LED_ROJO, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);

  digitalWrite(PIN_LED_VERDE, LOW);
  digitalWrite(PIN_LED_ROJO, LOW);
  digitalWrite(PIN_BUZZER, LOW);

  ESP32PWM::allocateTimer(0);
  servoPuerta.setPeriodHertz(50);  // 50 Hz es el estándar para servos analógicos
  servoPuerta.attach(PIN_SERVO, 500, 2400);  // rango típico de pulso en µs para MG90S
  servoPuerta.write(SERVO_ANGULO_CERRADO);
  puertaEstaCerrada = true;

  WiFi.begin(SSID_WIFI, PASSWORD_WIFI);
  Serial.print("Conectando a WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  Serial.print("Conectado. IP del ESP32 (esclusa 1): ");
  Serial.println(WiFi.localIP());
  Serial.println("-> IP en ESP32_BASE_URL dentro de config.py (lado laptop)");

  servidor.on("/abrir", HTTP_POST, manejarAbrir);
  servidor.on("/denegar", HTTP_POST, manejarDenegar);
  servidor.on("/estado", HTTP_GET, manejarEstado);
  servidor.onNotFound(manejarNoEncontrado);

  servidor.begin();
  Serial.println("Servidor HTTP iniciado en el puerto 80");
}

void loop() {
  servidor.handleClient();
}
