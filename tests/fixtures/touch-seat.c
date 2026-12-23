/* Private headless wl_touch protocol test: stdin is an inherited connected
 * socketpair, not a display name. No physical input, host seat or display. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdlib.h>
#include <unistd.h>
#include <wayland-server.h>

static struct wl_display *d;
static struct wl_resource *touch, *surfaces[2];
static unsigned stage, nsurfaces;
static struct wl_listener destroyed;

static void down(struct wl_resource *surface, int id, int x, int y, int time) {
    wl_touch_send_down(touch, wl_display_next_serial(d), time, surface, id,
                       wl_fixed_from_int(x), wl_fixed_from_int(y));
}
static void motion(int id, int x, int y, int t) {
    wl_touch_send_motion(touch, t, id, wl_fixed_from_int(x), wl_fixed_from_int(y));
}
static void up(int id, int time) { wl_touch_send_up(touch, wl_display_next_serial(d), time, id); }
static void advance(struct wl_client *c, struct wl_resource *surface) {
    (void)c;
    assert(touch && nsurfaces == 2 && surface == surfaces[0]);
    switch (stage++) {
    case 0: down(surfaces[1], 20, 960, 540, 10); up(20, 15); break; /* Not our overlay */
    case 1: down(surface, 3, 960, 540, 20); motion(3, 360, 540, 25); break;
    case 2: motion(3, 660, 540, 30); up(3, 35); break; /* reverse 1 card before lift */
    case 3: down(surface, 3, 960, 540, 40); down(surface, 15, 965, 535, 42);
            up(3, 44); up(15, 45); break;
    case 4: down(surface, 3, 960, 540, 50); wl_touch_send_frame(touch);
            up(3, 55); wl_touch_send_cancel(touch); return; /* pending up, NO frame */
    case 5: down(surface, 3, 960, 540, 60); motion(3, 961, 400, 65); up(3, 73); break;
    case 6: down(surface, 3, 960, 540, 80); up(3, 95); break; /* actual short tap */
    default: abort();
    }
    wl_touch_send_frame(touch);
}
static void destroy(struct wl_client *c, struct wl_resource *r) { (void)c; wl_resource_destroy(r); }
static const struct wl_surface_interface surface_impl = { .destroy = destroy, .commit = advance };
static void make_surface(struct wl_client *c, struct wl_resource *r, uint32_t id) {
    assert(nsurfaces < 2);
    struct wl_resource *s = wl_resource_create(c, &wl_surface_interface, wl_resource_get_version(r), id);
    assert(s);
    wl_resource_set_implementation(s, &surface_impl, NULL, NULL);
    surfaces[nsurfaces++] = s;
}
static const struct wl_compositor_interface compositor = { .create_surface = make_surface };
static void bind_compositor(struct wl_client *c, void *data, uint32_t v, uint32_t id) {
    (void)data;
    struct wl_resource *r = wl_resource_create(c, &wl_compositor_interface, v, id);
    assert(r); wl_resource_set_implementation(r, &compositor, NULL, NULL);
}
static const struct wl_touch_interface touch_impl = { .release = destroy };
static void get_touch(struct wl_client *c, struct wl_resource *r, uint32_t id) {
    assert(!touch);
    touch = wl_resource_create(c, &wl_touch_interface, wl_resource_get_version(r), id);
    assert(touch); wl_resource_set_implementation(touch, &touch_impl, NULL, NULL);
}
static const struct wl_seat_interface seat = { .get_touch = get_touch, .release = destroy };
static void bind_seat(struct wl_client *c, void *data, uint32_t v, uint32_t id) {
    (void)data;
    struct wl_resource *r = wl_resource_create(c, &wl_seat_interface, v, id);
    assert(r); wl_resource_set_implementation(r, &seat, NULL, NULL);
    wl_seat_send_capabilities(r, WL_SEAT_CAPABILITY_TOUCH);
}
static void client_destroyed(struct wl_listener *l, void *data) {
    (void)l; (void)data; wl_display_terminate(d);
}
int main(void) {
    alarm(15);
    d = wl_display_create(); assert(d);
    assert(wl_global_create(d, &wl_compositor_interface, 4, NULL, bind_compositor));
    assert(wl_global_create(d, &wl_seat_interface, 7, NULL, bind_seat));
    struct wl_client *c = wl_client_create(d, STDIN_FILENO); assert(c);
    destroyed.notify = client_destroyed; wl_client_add_destroy_listener(c, &destroyed);
    wl_display_run(d); wl_display_destroy(d);
    return stage == 7 ? EXIT_SUCCESS : EXIT_FAILURE;
}
