#include <Arduino.h>

/*
  EMSO - ESP32 GPS bridge
  Reads the GPS module's NMEA sentences on UART2 and forwards them, unchanged,
  over USB serial to the dashboard (ui/gps_nmea.py).

  Wiring (GPS module -> ESP32):
    VCC -> 3.3V      GND -> GND
    TX  -> GPIO16 (RX2)      RX -> GPIO17 (TX2)

  USB serial to the PC: 115200 baud. GPS UART: 9600 baud (NEO-6M default).
  Lines starting with '#' are status messages; the dashboard ignores them
  (it only parses lines starting with '$').
*/

static const int GPS_RX_PIN = 16;      // ESP32 receives here  <- GPS TX
static const int GPS_TX_PIN = 17;      // ESP32 transmits here -> GPS RX
static const uint32_t GPS_BAUD = 9600;
static const uint32_t USB_BAUD = 115200;

unsigned long lastByteMs = 0;
unsigned long lastStatusMs = 0;
unsigned long bytesFromGps = 0;

void setup() {
  Serial.begin(USB_BAUD);
  Serial2.begin(GPS_BAUD, SERIAL_8N1, GPS_RX_PIN, GPS_TX_PIN);
  delay(200);
  Serial.println("# EMSO GPS bridge started: GPS on UART2 (RX=GPIO16, TX=GPIO17) @ 9600");
}

void loop() {
  // GPS -> PC: forward every byte as-is.
  while (Serial2.available()) {
    Serial.write(Serial2.read());
    bytesFromGps++;
    lastByteMs = millis();
  }

  // Every 5 s, if the GPS has gone quiet, say so (helps diagnose wiring).
  unsigned long now = millis();
  if (now - lastStatusMs > 5000) {
    lastStatusMs = now;
    if (bytesFromGps == 0) {
      Serial.println("# no data from GPS yet - check GPS TX -> GPIO16, power and GND");
    } else if (now - lastByteMs > 5000) {
      Serial.println("# GPS data stopped - check wiring/power");
    }
  }
}
