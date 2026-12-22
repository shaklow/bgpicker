/* Test-only fixed gestures for the private headless session. Not installed with BgPicker. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include "vptr.h"

struct globals {
    struct zwlr_virtual_pointer_manager_v1 *manager;
    struct wl_seat *seat;
};
static void found(void *data, struct wl_registry *reg, uint32_t name, const char *iface,
                  uint32_t version) {
    (void)version;
    struct globals *g = data;
    if (!strcmp(iface, zwlr_virtual_pointer_manager_v1_interface.name) && !g->manager)
        g->manager = wl_registry_bind(reg, name, &zwlr_virtual_pointer_manager_v1_interface, 1);
    else if (!strcmp(iface, wl_seat_interface.name) && !g->seat)
        g->seat = wl_registry_bind(reg, name, &wl_seat_interface, 1);
}
static void gone(void *data, struct wl_registry *reg, uint32_t name) {
    (void)data; (void)reg; (void)name;
}
static const struct wl_registry_listener listener = { found, gone };
static uint32_t now_ms(void) {
    struct timespec ts; assert(!clock_gettime(CLOCK_MONOTONIC, &ts));
    return (uint32_t)((uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}
static void sleep_ms(long n) {
    struct timespec ts = {0, n * 1000000}; nanosleep(&ts, NULL);
}
static void finger_axis(struct zwlr_virtual_pointer_v1 *p, uint32_t axis, double amount) {
    if (amount == 0) zwlr_virtual_pointer_v1_axis_stop(p, now_ms(), axis);
    else zwlr_virtual_pointer_v1_axis(p, now_ms(), axis, wl_fixed_from_double(amount));
    zwlr_virtual_pointer_v1_axis_source(p, WL_POINTER_AXIS_SOURCE_FINGER);
}
int main(int argc, char **argv) {
    // Test harness passes the exact socket it created. Never connect to a default display.
    const char *guard = getenv("BGPICKER_TEST_PRIVATE_DISPLAY"), *backend = getenv("WLR_BACKENDS");
    const char *display = getenv("WAYLAND_DISPLAY");
    if (argc != 4 || !guard || !display || strcmp(guard, display) || strchr(display,'/')
        || !backend || strcmp(backend,"headless")) return 2;
    int x = !strcmp(argv[1],"finger-right"), y = !strcmp(argv[1],"finger-down");
    if (!x && !y && strcmp(argv[1],"wheel-up")) return 2;
    struct wl_display *d = wl_display_connect(guard); assert(d);
    struct wl_registry *reg = wl_display_get_registry(d); struct globals g = {0};
    wl_registry_add_listener(reg, &listener, &g);
    assert(wl_display_roundtrip(d) >= 0);
    if (!g.manager || !g.seat) { fputs("Headless compositor has no virtual pointer/seat\n",stderr); return 3; }
    struct zwlr_virtual_pointer_v1 *p = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(g.manager,g.seat);
    assert(wl_display_roundtrip(d) >= 0);
    // Advertise a pointer *before* the picker binds its seat, as on a real tablet.
    // The compositor processing a request doesn't mean every other client has bound it.
    FILE *ready = fopen(argv[2], "wx"); assert(ready); fclose(ready);
    for (int i = 0; access(argv[3], F_OK); ++i) {
        if (i == 200) { fputs("No private picker-ready signal\n", stderr); return 4; }
        sleep_ms(50);
    }
    // A real two-finger scroll holds the existing cursor position. A synthetic absolute
    // warp can leave the focused overlay on a pointer-only seat and send axes elsewhere.
    if (x || y) {
        // Distinct sub-threshold frames, a small diagonal component, then real axis stops.
        // Default 80 units/card: move 3.9 cards forward, then reverse 1.3
        // without lifting. The old one-item latch and ignoring the reversal
        // both land on different files from the expected fourth image.
        for (int i = 0; i < (x ? 32 : 6); ++i) {
            finger_axis(p, WL_POINTER_AXIS_HORIZONTAL_SCROLL, x ? (i < 24 ? 13 : -13) : 2);
            finger_axis(p, WL_POINTER_AXIS_VERTICAL_SCROLL, y ? 13 : 2);
            zwlr_virtual_pointer_v1_frame(p);
            assert(wl_display_roundtrip(d) >= 0);
            sleep_ms(15);
        }
        finger_axis(p, WL_POINTER_AXIS_HORIZONTAL_SCROLL, 0);
        finger_axis(p, WL_POINTER_AXIS_VERTICAL_SCROLL, 0);
    } else {
        zwlr_virtual_pointer_v1_axis_discrete(p,now_ms(),WL_POINTER_AXIS_VERTICAL_SCROLL,wl_fixed_from_int(-15),-1);
        zwlr_virtual_pointer_v1_axis_source(p, WL_POINTER_AXIS_SOURCE_WHEEL);
    }
    zwlr_virtual_pointer_v1_frame(p);
    assert(wl_display_roundtrip(d) >= 0);
    sleep_ms(75);
    zwlr_virtual_pointer_v1_destroy(p);
    zwlr_virtual_pointer_manager_v1_destroy(g.manager);
    wl_seat_destroy(g.seat); wl_registry_destroy(reg);
    assert(wl_display_roundtrip(d) >= 0); wl_display_disconnect(d);
    return 0;
}
