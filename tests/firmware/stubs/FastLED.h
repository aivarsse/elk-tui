// Minimal stand-in for FastLED.h, mirroring the API calls main.cpp makes.
#pragma once
#include <stdint.h>
enum EOrder { RGB, GRB, BRG };
template <uint8_t DATA_PIN, EOrder RGB_ORDER> class WS2812B {};
template <uint8_t DATA_PIN, EOrder RGB_ORDER> class WS2815 {};
struct CRGB {
  enum HTMLColorCode { Black = 0 };
  uint8_t r = 0, g = 0, b = 0;
  CRGB() {}
  CRGB(uint8_t r_, uint8_t g_, uint8_t b_) : r(r_), g(g_), b(b_) {}
  CRGB(HTMLColorCode) {}
};
struct CFastLED {
  template <template <uint8_t, EOrder> class CHIPSET, uint8_t DATA_PIN, EOrder RGB_ORDER>
  void addLeds(CRGB*, int) {}
  void setMaxPowerInVoltsAndMilliamps(uint8_t, uint32_t) {}
  void clear(bool = false) {}
  void show() {}
};
extern CFastLED FastLED;
