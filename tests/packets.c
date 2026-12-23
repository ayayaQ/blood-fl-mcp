// Exercise the actual parser without publishing MIDI ports.
#include <assert.h>
#include "../native/port.c"

static void feed(const char *bytes) {
    while (*bytes) consume((uint8_t)*bytes++);
}

int main(void) {
    memcpy(tag, "abcd1234", 9);
    waiting = 1;
    feed("\xf0\x7d" "BF1R1234abcd0000.bad\xf7"); // stale
    feed("\xf0\x7d" "BF1Rabcd12340001.bad\xf7"); // out of order
    feed("\xf0\x7d" "BF1Rabcd12340000!bad\xf7"); // invalid marker
    assert(length == 0 && waiting);
    consume(0xf0);
    for (int i = 0; i < 500; i++) consume(0x11);
    consume(0xf7);
    assert(length == 0 && waiting);
    feed("\xf0\x7d" "BF1Rabcd12340000+pa");
    consume(0xf8); // interleaved MIDI clock
    feed("rt1\xf7");
    assert(length == 5 && sequence == 1 && waiting);
    feed("\xf0\x7d" "BF1Rabcd12340000+duplicate\xf7");
    feed("\xf0\x7d" "BF1Rabcd12340001.part2\xf7");
    assert(!waiting && length == 10 && !memcmp(reply, "part1part2", 10));
    puts("MIDI frame checks passed");
    return 0;
}
