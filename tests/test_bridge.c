/* Exercise the real monitor update loop with no USB traffic or VNC server. */
#include <fxlink/devices.h>
static int attempts, accept_frame;
#define fxlink_device_finish_bulk_IN(...) NULL
#define fxlink_device_start_bulk_OUT(...) (++attempts, accept_frame)
#define main bridge_main
#include "../cg-virtual-monitor/vnc-client/src/main.c"
#undef main

int main(void)
{
    static uint32_t pixels[CALC_WIDTH * CALC_HEIGHT];
    static uint16_t a[CALC_WIDTH * CALC_HEIGHT], b[CALC_WIDTH * CALC_HEIGHT];
    rfbClient client = {.width = CALC_WIDTH, .height = CALC_HEIGHT,
                        .frameBuffer = (void *)pixels};
    struct fxlink_comm comm = {0};
    struct fxlink_device dev = {.comm = &comm};
    struct monitor mon = {.client = &client, .calc = &dev,
        .fb16_be = a, .fb16_be_tmp = b, .needs_update = true, .force_frame = true};
    app.display_calc = true;
    app.devices.count = 1;
    app.devices.devices = &dev;
    rfbClientSetClientData(&client, NULL, &mon);
    monitor_update(&mon, 0);
    assert(!attempts && mon.force_frame); /* waiting for the first frame */
    fb_damage(&client, 0, 0, 1, 1);
    fb_update(&client);
    monitor_update(&mon, 0);
    assert(attempts == 1 && mon.needs_update && mon.force_frame && mon.fb16_be == a);
    accept_frame = 1;
    monitor_update(&mon, 0);
    assert(attempts == 2 && mon.fb16_be == b && !mon.needs_update);
    assert(!mon.force_frame && !mon.dirty.x1);
    fb_damage(&client, 0, 0, 1, 1);
    fb_update(&client);
    monitor_update(&mon, 0);
    assert(attempts == 2 && !mon.needs_update); /* duplicate */

    comm.ftransfer_OUT = (void *)&comm; /* busy */
    pixels[0] = 0xffffff;
    fb_damage(&client, 0, 0, 1, 1);
    fb_update(&client);
    monitor_update(&mon, 0);
    assert(attempts == 2 && mon.needs_update);
    pixels[2] = 0xffffff;
    fb_damage(&client, 2, 0, 1, 1);
    fb_update(&client);
    comm.ftransfer_OUT = NULL;
    monitor_update(&mon, 0);
    assert(attempts == 3 && mon.fb16_be == a && a[0] == 0xffff && a[2] == 0xffff);
    mon.force_frame = mon.needs_update = true; /* reconnect to the same image */
    monitor_update(&mon, 0);
    assert(attempts == 4 && !mon.force_frame && !mon.needs_update);
    puts("Bridge update tests passed");
    return 0;
}
