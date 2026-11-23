// elk-tui strip firmware: shows Adalight frames from USB serial on an
// addressable LED strip. It never starts Wi-Fi or Bluetooth: the strip can
// only be controlled through the USB cable.
#include <Arduino.h>
#include <FastLED.h>

#include "adalight.h"

#ifndef LED_PIN
#define LED_PIN 16
#endif
#ifndef LED_TYPE
#define LED_TYPE WS2812B  // also right for WS2815 (same protocol)
#endif
#ifndef COLOR_ORDER
#define COLOR_ORDER GRB
#endif
#ifndef MAX_LEDS
#define MAX_LEDS 300
#endif
#ifndef LED_VOLTS
#define LED_VOLTS 5
#endif
#ifndef MAX_MILLIAMPS
#define MAX_MILLIAMPS 4000  // FastLED dims everything to stay under this
#endif
#ifndef BAUD
#define BAUD 921600
#endif
#ifndef IDLE_OFF_MS
#define IDLE_OFF_MS 5000  // no frames for this long (PC asleep, app closed): LEDs off
#endif

CRGB leds[MAX_LEDS];
AdalightParser<MAX_LEDS> parser;
static uint32_t last_frame = 0;
static uint32_t last_hello = 0;
static bool lit = false;

void setup() {
#if !ARDUINO_USB_CDC_ON_BOOT
  Serial.setRxBufferSize(4096);  // a whole frame fits while the strip is being updated
#endif
  Serial.begin(BAUD);
  FastLED.addLeds<LED_TYPE, LED_PIN, COLOR_ORDER>(leds, MAX_LEDS);
  FastLED.setMaxPowerInVoltsAndMilliamps(LED_VOLTS, MAX_MILLIAMPS);
  FastLED.clear(true);
}

void loop() {
  uint32_t now = millis();
  int avail = Serial.available();
  while (avail-- > 0) {
    if (parser.feed((uint8_t)Serial.read(), now)) {
      uint16_t n = parser.count();
      for (uint16_t i = 0; i < MAX_LEDS; i++) {
        leds[i] = i < n ? CRGB(parser.r(i), parser.g(i), parser.b(i)) : CRGB(CRGB::Black);
      }
      FastLED.show();
      last_frame = now;
      lit = true;
    }
  }
  if (lit && now - last_frame > IDLE_OFF_MS) {
    FastLED.clear(true);
    lit = false;
  }
  // While idle, greet once a second so elk-tui can tell this board from other serial devices.
  if (now - last_frame > 1000 && now - last_hello > 1000) {
    Serial.print("Ada\n");
    last_hello = now;
  }
}
