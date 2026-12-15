#ifndef CGVM_FRAME_H
#define CGVM_FRAME_H

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#define CALC_WIDTH 396
#define CALC_HEIGHT 224
#define FRAME_BYTES (CALC_WIDTH * CALC_HEIGHT * sizeof(uint16_t))

/* Union of all VNC rectangles since the last accepted USB transfer. */
struct damage {
    int x0, y0, x1, y1;
};

static inline void mark_damage(struct damage *d, int x, int y, int w, int h)
{
    if (x < 0 || y < 0 || x >= CALC_WIDTH || y >= CALC_HEIGHT || w <= 0 || h <= 0)
        return;
    int right = w >= CALC_WIDTH - x ? CALC_WIDTH : x + w;
    int bottom = h >= CALC_HEIGHT - y ? CALC_HEIGHT : y + h;
    if (!d->x1 || x < d->x0) d->x0 = x;
    if (!d->y1 || y < d->y0) d->y0 = y;
    if (right > d->x1) d->x1 = right;
    if (bottom > d->y1) d->y1 = bottom;
}

/* The calculator expects complete frames. Convert only changed regions
   and ignore differences that disappear when converted to RGB565. */
static inline bool prepare_frame(uint16_t *dst, const uint16_t *last,
    const uint32_t *src, int width, int height, struct damage d, bool force)
{
    bool full = force || !d.x1 || width != CALC_WIDTH || height != CALC_HEIGHT;
    if (full) {
        d = (struct damage){0};
        mark_damage(&d, 0, 0, width, height);
        if (width < CALC_WIDTH || height < CALC_HEIGHT)
            memset(dst, 0, FRAME_BYTES);
    }
    if (!full && (d.x0 || d.y0 || d.x1 < CALC_WIDTH || d.y1 < CALC_HEIGHT))
        memcpy(dst, last, FRAME_BYTES);

    bool changed = force;
    for (int y = d.y0; y < d.y1; y++) {
        int start = y * CALC_WIDTH + d.x0;
        for (int x = d.x0; x < d.x1; x++) {
            uint32_t rgb = src[y * width + x];
            uint16_t c = ((rgb >> 8) & 0xf800) | ((rgb >> 5) & 0x07e0) | ((rgb >> 3) & 0x001f);
            dst[y * CALC_WIDTH + x] = (uint16_t)((c >> 8) | (c << 8));
        }
        if (!changed && memcmp(dst + start, last + start, (d.x1 - d.x0) * sizeof(*dst)))
            changed = true;
    }
    if (!changed && full)
        changed = memcmp(dst, last, FRAME_BYTES) != 0;
    return changed;
}

#endif
