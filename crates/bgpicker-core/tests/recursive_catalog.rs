use bgpicker_core::{
    catalog::{image_thumbnail_cache_key, list_videos_in, IMAGE_EXTENSIONS},
    discovery::{media, scenes},
};
use std::{fs, os::unix::fs::{symlink, PermissionsExt}, path::{Path, PathBuf},
          sync::atomic::{AtomicUsize, Ordering}};

struct Library(PathBuf);
impl Library {
    fn new() -> Self {
        static ID: AtomicUsize = AtomicUsize::new(0);
        let root = std::env::temp_dir().join(format!("bgpicker-recursive-{}-{}", std::process::id(), ID.fetch_add(1, Ordering::Relaxed)));
        fs::create_dir(&root).unwrap();
        Self(root)
    }
    fn put(&self, name: &str) -> PathBuf {
        let path = self.0.join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, name.as_bytes()).unwrap();
        path
    }
}
impl Drop for Library { fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); } }

#[test]
fn relative_names_cache_identity_and_repeat_scan() {
    let t = Library::new();
    let first = t.put("photos/A/deep/same.PNG");
    let last = t.put("photos/z/same.PNG");
    t.put("photos/.hidden/file.jpg");
    let photos = t.0.join("photos");
    let scan = || media(&photos, IMAGE_EXTENSIONS, "image", None).unwrap();
    assert_eq!(scan(), vec![("A/deep/same.PNG".into(), first.clone()), ("z/same.PNG".into(), last.clone())]);
    assert_ne!(image_thumbnail_cache_key(&first).unwrap(), image_thumbnail_cache_key(&last).unwrap());
    fs::remove_file(first).unwrap();
    let new = t.put("photos/新 相册/new.webp");
    assert_eq!(scan(), vec![("z/same.PNG".into(), last), ("新 相册/new.webp".into(), new)]);
}

#[test]
fn explicit_root_link_is_ok_but_nested_links_cannot_escape_or_cycle() {
    let t = Library::new();
    let clip = t.put("media/child/clip.MP4");
    let outside = t.put("private/outside.mkv");
    let root = t.0.join("media");
    let alias = t.0.join("selected");
    symlink(&root, &alias).unwrap();
    symlink(&clip, root.join("alias.mp4")).unwrap();
    symlink(&outside, root.join("escape.mkv")).unwrap();
    symlink(&root, root.join("child/back")).unwrap();
    symlink(t.0.join("private"), root.join("directory-alias")).unwrap();
    symlink(root.join("missing"), root.join("missing.mp4")).unwrap();
    assert_eq!(list_videos_in(&alias, None), vec![clip]);
}

#[test]
fn a_bad_subdirectory_does_not_hide_its_siblings() {
    let t = Library::new();
    t.put("media/locked/lost.mp4");
    let ok = t.put("media/good/ok.mp4");
    let locked = t.0.join("media/locked");
    fs::set_permissions(&locked, fs::Permissions::from_mode(0)).unwrap();
    // makepkg/check runs unprivileged; when run as root, Unix legitimately allows access.
    if fs::read_dir(&locked).is_err() {
        assert_eq!(list_videos_in(&t.0.join("media"), None), vec![ok]);
    }
    fs::set_permissions(&locked, fs::Permissions::from_mode(0o700)).unwrap();
}

#[test]
fn same_named_scenes_stay_distinct_and_valid_boundary_prunes_the_subtree() {
    let t = Library::new();
    for scene in ["art/layers/A/scene", "art/layers/A/scene/ignored", "art/layers/B/scene",
                  "art/layers/invalid", "art/layers/invalid/valid-child", "art/ordinary-numbered-album"] {
        t.put(&format!("{scene}/01-one.png"));
        t.put(&format!("{scene}/02-two.png"));
    }
    t.put("art/layers/A/scene/inside/clip.mp4");
    let layered = t.0.join("art/layers");
    let names = scenes(&layered, |p| p.file_name() != Some(std::ffi::OsStr::new("invalid")))
        .into_iter().map(|(name, _)| name).collect::<Vec<_>>();
    assert_eq!(names, vec!["A/scene", "B/scene", "invalid/valid-child"]);
    let static_names = media(&t.0.join("art"), IMAGE_EXTENSIONS, "image", Some(&layered)).unwrap()
        .into_iter().map(|(name,_)| name).collect::<Vec<_>>();
    assert_eq!(static_names, vec!["ordinary-numbered-album/01-one.png", "ordinary-numbered-album/02-two.png"]);
    assert!(list_videos_in(&t.0.join("art"), Some(&layered)).is_empty());
    assert!(media(Path::new("/this-path-does-not-exist-bgpicker-qa"), IMAGE_EXTENSIONS, "image", None).unwrap().is_empty());
}
