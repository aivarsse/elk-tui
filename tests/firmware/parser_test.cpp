// Host-side test of firmware/elk_strip/src/adalight.h. Built and run by tests/test_firmware_parser.py.
#include <stdio.h>
#include <string.h>

#include <vector>

#include "adalight.h"

static int failures = 0;
#define CHECK(cond, msg)                         \
  do {                                           \
    if (!(cond)) {                               \
      printf("FAIL: %s\n", msg);                 \
      failures++;                                \
    } else {                                     \
      printf("ok: %s\n", msg);                   \
    }                                            \
  } while (0)

static std::vector<uint8_t> frame(const std::vector<uint8_t>& rgb) {
  unsigned n = rgb.size() / 3 - 1;
  uint8_t hi = n >> 8, lo = n & 0xff;
  std::vector<uint8_t> out = {'A', 'd', 'a', hi, lo, (uint8_t)(hi ^ lo ^ 0x55)};
  out.insert(out.end(), rgb.begin(), rgb.end());
  return out;
}

template <class P>
static int feed_all(P& p, const std::vector<uint8_t>& bytes, uint32_t& t, uint32_t step = 0) {
  int frames = 0;
  for (uint8_t c : bytes) {
    frames += p.feed(c, t);
    t += step;
  }
  return frames;
}

int main() {
  uint32_t t = 1000;
  {
    AdalightParser<10> p;
    int n = feed_all(p, frame({1, 2, 3, 4, 5, 6}), t);
    CHECK(n == 1 && p.count() == 2 && p.r(0) == 1 && p.b(1) == 6, "valid frame is parsed");
  }
  {
    AdalightParser<10> p;
    std::vector<uint8_t> bytes = {'x', 'A', 'A', 'd', 'Z', 'A', 'd'};
    auto f = frame({9, 8, 7});
    bytes.insert(bytes.end(), f.begin(), f.end());
    CHECK(feed_all(p, bytes, t) == 1 && p.r(0) == 9, "garbage and false starts before a frame are skipped");
  }
  {
    AdalightParser<10> p;
    auto f = frame({1, 2, 3});
    f[5] ^= 0xff;  // break the checksum
    auto good = frame({4, 5, 6});
    f.insert(f.end(), good.begin(), good.end());
    CHECK(feed_all(p, f, t) == 1 && p.r(0) == 4, "bad checksum is ignored, next frame still read");
  }
  {
    AdalightParser<10> p;
    CHECK(feed_all(p, frame({'A', 'd', 'a', 'A', 'd', 'a'}), t) == 1 && p.r(0) == 'A' && p.count() == 2,
          "'Ada' inside colour data does not confuse the parser");
  }
  {
    AdalightParser<2> p;
    auto big = frame({1, 1, 1, 2, 2, 2, 3, 3, 3});
    auto ok = frame({7, 7, 7});
    big.insert(big.end(), ok.begin(), ok.end());
    CHECK(feed_all(p, big, t) == 1 && p.count() == 1 && p.r(0) == 7, "frame with too many LEDs is skipped");
  }
  {
    AdalightParser<10> p;
    auto cut = frame({1, 2, 3, 4, 5, 6});
    cut.resize(cut.size() - 2);  // host stopped mid-frame
    feed_all(p, cut, t);
    t += 200;  // long pause
    CHECK(feed_all(p, frame({7, 8, 9}), t) == 1 && p.count() == 1 && p.r(0) == 7,
          "a frame cut off mid-way is dropped after the timeout");
  }
  {
    AdalightParser<300> p;
    std::vector<uint8_t> rgb(300 * 3);
    for (size_t i = 0; i < rgb.size(); i++) rgb[i] = i & 0xff;
    int n = 0;
    for (int k = 0; k < 50; k++) n += feed_all(p, frame(rgb), t);
    CHECK(n == 50 && p.count() == 300 && p.b(299) == ((299 * 3 + 2) & 0xff), "50 back-to-back 300-LED frames");
  }
  {
    AdalightParser<10> p;
    uint32_t wrap = 0xFFFFFFF0u;  // millis() overflow during a frame
    auto f = frame({5, 6, 7});
    CHECK(feed_all(p, f, wrap, 3) == 1 && p.g(0) == 6, "millis() overflow mid-frame is harmless");
  }
  printf(failures ? "FAILED\n" : "ALL PASSED\n");
  return failures ? 1 : 0;
}
