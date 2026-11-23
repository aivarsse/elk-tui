// Minimal stand-in for Arduino.h: just what main.cpp uses, to syntax-check it on the PC.
#pragma once
#include <stddef.h>
#include <stdint.h>
uint32_t millis();
struct SerialStub {
  void setRxBufferSize(size_t) {}
  void begin(unsigned long) {}
  int available() { return 0; }
  int read() { return -1; }
  size_t print(const char*) { return 0; }
};
extern SerialStub Serial;
