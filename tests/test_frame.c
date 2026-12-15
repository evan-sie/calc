#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "../cg-virtual-monitor/vnc-client/src/frame.h"

static uint16_t prev[CALC_WIDTH * CALC_HEIGHT], next[CALC_WIDTH * CALC_HEIGHT];
static uint32_t pixels[CALC_WIDTH * CALC_HEIGHT];

static void verify(void)
{
    for (int i = 0; i < CALC_WIDTH * CALC_HEIGHT; ++i) {
        uint32_t c = pixels[i];
        int r = (c >> 16) & 255, g = (c >> 8) & 255, b = c & 255;
        uint16_t v = ((r & 0xf8) << 8) | ((g & 0xfc) << 3) | (b >> 3);
        assert(next[i] == (uint16_t)((v >> 8) | (v << 8)));
    }
}

int main(void)
{
    struct damage d = {0};
    assert(prepare_frame(next, prev, pixels, CALC_WIDTH, CALC_HEIGHT, d, true));
    assert(!prepare_frame(next, prev, pixels, CALC_WIDTH, CALC_HEIGHT, d, false));
    pixels[0] = 0x070307;
    mark_damage(&d, 0, 0, 1, 1);
    assert(!prepare_frame(next, prev, pixels, CALC_WIDTH, CALC_HEIGHT, d, false));
    for(int i = 0; i < 200; ++i) {
        d = (struct damage){0};
        for (int j = 0; j < 3; ++j) {
            int x = rand() % CALC_WIDTH, y = rand() % CALC_HEIGHT;
            pixels[y * CALC_WIDTH + x] ^= 0xfffeff;
            mark_damage(&d, x, y, 4, 6);
        }
        assert(prepare_frame(next, prev, pixels, CALC_WIDTH, CALC_HEIGHT, d, false));
        verify();
        memcpy(prev, next, FRAME_BYTES);
        assert(!prepare_frame(next, prev, pixels, CALC_WIDTH, CALC_HEIGHT, d, false));
    }
    assert(prepare_frame(next, prev, pixels, CALC_WIDTH, CALC_HEIGHT, d, true));
    verify();
    assert(prepare_frame(next, prev, pixels, 1, 1, d, true));
    for (int i=1; i<CALC_WIDTH*CALC_HEIGHT; i++) assert(next[i] == 0);
    puts("RGB565 conversion, reconnect, clipping, merged damage and duplicate suppression passed");
    return 0;
}
