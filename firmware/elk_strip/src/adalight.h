// Adalight frame parser: "Ada", LED count - 1 (high, low byte), checksum
// (high ^ low ^ 0x55), then R G B per LED. Plain C++ with no Arduino
// dependencies, so it is unit-tested on the PC (tests/firmware/parser_test.cpp).
#pragma once
#include <stddef.h>
#include <stdint.h>

template <uint16_t N_LEDS>
class AdalightParser {
 public:
  // A frame interrupted for longer than this is dropped, so a cut-off frame
  // can't swallow the start of the next one.
  static const uint32_t BYTE_TIMEOUT_MS = 50;

  // Feed one byte received at time `now_ms`. Returns true when a complete,
  // valid frame has arrived; read it with count() and r()/g()/b().
  bool feed(uint8_t c, uint32_t now_ms) {
    if (state_ == DATA && now_ms - last_ms_ > BYTE_TIMEOUT_MS) state_ = SYNC0;
    last_ms_ = now_ms;
    switch (state_) {
      case SYNC0:
        if (c == 'A') state_ = SYNC1;
        break;
      case SYNC1:
        state_ = c == 'd' ? SYNC2 : (c == 'A' ? SYNC1 : SYNC0);
        break;
      case SYNC2:
        state_ = c == 'a' ? HI : (c == 'A' ? SYNC1 : SYNC0);
        break;
      case HI:
        hi_ = c;
        state_ = LO;
        break;
      case LO:
        lo_ = c;
        state_ = CHECK;
        break;
      case CHECK:
        if (c == (uint8_t)(hi_ ^ lo_ ^ 0x55)) {
          uint32_t n = (((uint32_t)hi_ << 8) | lo_) + 1;
          if (n <= N_LEDS) {
            count_ = (uint16_t)n;
            pos_ = 0;
            state_ = DATA;
          } else {
            state_ = SYNC0;  // more LEDs than this build supports: ignore
          }
        } else {
          state_ = c == 'A' ? SYNC1 : SYNC0;
        }
        break;
      case DATA:
        buf_[pos_++] = c;
        if (pos_ == (size_t)count_ * 3) {
          state_ = SYNC0;
          frame_count_ = count_;
          return true;
        }
        break;
    }
    return false;
  }

  uint16_t count() const { return frame_count_; }
  uint8_t r(uint16_t i) const { return buf_[3 * i]; }
  uint8_t g(uint16_t i) const { return buf_[3 * i + 1]; }
  uint8_t b(uint16_t i) const { return buf_[3 * i + 2]; }

 private:
  enum State { SYNC0, SYNC1, SYNC2, HI, LO, CHECK, DATA };
  State state_ = SYNC0;
  uint8_t hi_ = 0, lo_ = 0;
  uint16_t count_ = 0, frame_count_ = 0;
  size_t pos_ = 0;
  uint32_t last_ms_ = 0;
  uint8_t buf_[N_LEDS * 3];
};
