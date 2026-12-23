//! Test the actual core protocol on a private fd and the production frame decoder/UI,
//! separately from the compositor/graphics smoke tests and from hardware acceptance.
use super::{TouchWire, *};
use bgpicker_core::CatalogEntry;
use std::os::unix::net::UnixStream;
use std::process::{Command, Stdio};
use wayland_client::WEnum;
use wayland_client::globals::GlobalListContents;
use wayland_client::protocol::{wl_compositor::WlCompositor, wl_registry, wl_seat};

struct Client {
    ui: PickerUi,
    overlay: WlSurface,
    touch: Option<WlTouch>,
    wire: TouchWire,
    out: Vec<PickerActionOut>,
}
impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for Client {
    fn event(
        _: &mut Self,
        _: &wl_registry::WlRegistry,
        _: wl_registry::Event,
        _: &GlobalListContents,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
    }
}
wayland_client::delegate_noop!(Client: ignore WlCompositor);
wayland_client::delegate_noop!(Client: ignore WlSurface);
impl Dispatch<WlSeat, ()> for Client {
    fn event(
        s: &mut Self,
        seat: &WlSeat,
        event: wl_seat::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        if let wl_seat::Event::Capabilities {
            capabilities: WEnum::Value(c),
        } = event
        {
            assert_eq!(c, wl_seat::Capability::Touch);
            s.touch = Some(seat.get_touch(qh, ()));
        }
    }
}
impl Dispatch<WlTouch, ()> for Client {
    fn event(
        s: &mut Self,
        _: &WlTouch,
        e: wl_touch::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let Some(input) = s.wire.event(Some(&s.overlay), e) {
            s.out.extend(s.ui.handle_input(input));
        }
    }
}
fn entry(name: &str) -> CatalogEntry {
    CatalogEntry {
        file_name: name.into(),
        file_url: String::new(),
        thumbnail_url: String::new(),
        original_path: format!("/examples/{name}"),
        thumbnail_error: None,
    }
}
#[test]
fn private_wayland_touch_only_seat_drives_real_picker_gestures() {
    // All supported native builds already have cc and the libwayland dev package.
    let tmp = std::env::temp_dir().join(format!("bgpicker-wl-touch-{}", std::process::id()));
    std::fs::create_dir(&tmp).unwrap();
    let exe = tmp.join("touch-seat");
    let source = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../tests/fixtures/touch-seat.c"
    );
    assert!(
        Command::new("cc")
            .args(["-std=c11", "-Wall", "-Wextra", "-Werror", source, "-o"])
            .arg(&exe)
            .arg("-lwayland-server")
            .status()
            .unwrap()
            .success()
    );
    let (a, b) = UnixStream::pair().unwrap();
    let mut server = Command::new(&exe)
        .stdin(Stdio::from(OwnedFd::from(b)))
        .spawn()
        .unwrap();
    std::fs::remove_file(exe).unwrap();
    std::fs::remove_dir(tmp).unwrap();
    {
        let conn = Connection::from_socket(a).unwrap();
        let (g, mut q) = registry_queue_init::<Client>(&conn).unwrap();
        let qh = q.handle();
        let comp: WlCompositor = g.bind(&qh, 1..=4, ()).unwrap();
        let _seat: WlSeat = g.bind(&qh, 1..=7, ()).unwrap();
        let overlay = comp.create_surface(&qh, ());
        let _other = comp.create_surface(&qh, ());
        let mut ui = PickerUi::new(PickerConfig::default(), 1920., 1080.);
        ui.handle_input(PickerInput::SetViewport {
            width: 1920.,
            height: 1080.,
            scale: 2.0,
        });
        ui.handle_input(PickerInput::SetCatalog {
            images: vec![entry("a"), entry("b"), entry("c"), entry("d")],
            videos: vec![entry("v")],
        });
        ui.handle_input(PickerInput::StartOpen);
        let mut s = Client {
            ui,
            overlay,
            touch: None,
            wire: TouchWire::default(),
            out: vec![],
        };
        for _ in 0..50 {
            s.ui.tick(0.016, &mut s.out);
        }
        q.roundtrip(&mut s).unwrap();
        assert!(s.touch.is_some());
        for i in 0..7 {
            s.overlay.commit();
            q.roundtrip(&mut s).unwrap();
            for _ in 0..60 {
                s.ui.tick(0.016, &mut s.out);
            }
            if i < 6 {
                assert!(s.out.is_empty(), "stage {i}: {:?}", s.out);
            }
            if i == 0 {
                assert_eq!(s.ui.current_index(), 0);
            }
            if i == 1 {
                assert_eq!(s.ui.current_index(), 2);
            }
            if (2..=4).contains(&i) {
                assert_eq!(s.ui.current_index(), 1);
            }
            if i == 5 {
                assert_eq!(s.ui.page(), Page::Video);
            }
            if i == 6 {
                assert!(s.out.iter().any(|a| matches!(a,
                PickerActionOut::ApplyVideo(_, path) if path == "/examples/v")));
            }
        }
        // Explicitly disconnect; core Wayland uses reference-counted proxies.
    }
    assert!(server.wait().unwrap().success());
}
