//! On-demand filesystem discovery. No watch/polling on the render thread.
use crate::catalog::CatalogError;
use std::collections::{HashMap, HashSet};
use std::fs;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

pub struct Entry {
    pub name: PathBuf, // path under the root, including a file symlink's own name
    pub actual: PathBuf,
    regular: bool,
}

pub fn extension(path: &Path, allowed: &[&str]) -> bool {
    path.extension().and_then(|v| v.to_str())
        .is_some_and(|v| allowed.contains(&v.to_ascii_lowercase().as_str()))
}

// An explicitly configured root can itself be a symlink. We never descend through
// symlinks below it, nor through an already visited inode (including bind cycles).
// A broken/unreadable child does not hide its siblings; a bad root remains visible
// to the caller. A budget of four thumbnail workers is applied by catalog.rs.
fn walk<F>(root: &Path, kind: &'static str, mut visit: F) -> Result<(), CatalogError>
where F: FnMut(&Path, &Path, &[Entry]) -> bool {
    let root = match root.canonicalize() {
        Ok(p) => p,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(()),
        Err(e) => return Err(e.into()),
    };
    if !root.is_dir() {
        return Err(CatalogError::NotADirectory { kind, path: root });
    }
    let mut pending = vec![root.clone()];
    let mut seen = HashSet::new();
    while let Some(dir) = pending.pop() {
        let Ok(meta) = fs::symlink_metadata(&dir) else { continue };
        if !meta.is_dir() || !seen.insert((meta.dev(), meta.ino())) { continue; }
        let children = match fs::read_dir(&dir) {
            Ok(r) => r,
            Err(e) if dir == root => return Err(e.into()),
            Err(_) => continue,
        };
        let mut dirs = Vec::new();
        let mut files = Vec::new();
        for item in children.flatten() {
            if item.file_name().as_bytes().first() == Some(&b'.') { continue; }
            let path = item.path();
            let Ok(kind) = item.file_type() else { continue };
            if kind.is_dir() { dirs.push(path); }
            else if kind.is_file() { files.push(Entry { name: path.clone(), actual: path, regular: true }); }
            else if kind.is_symlink() {
                // Only regular-file aliases inside this root. Directory aliases
                // (even to a parent), links escaping the root, and devices are skipped.
                let Ok(actual) = path.canonicalize() else { continue };
                if actual.starts_with(&root) && actual.is_file() {
                    files.push(Entry { name: path, actual, regular: false });
                }
            }
        }
        if !visit(&root, &dir, &files) { continue; }
        dirs.sort();
        pending.extend(dirs.into_iter().rev());
    }
    Ok(())
}

fn scene_layers(files: &[Entry]) -> Option<Vec<&Entry>> {
    let mut numbered = Vec::new();
    for f in files {
        if !extension(&f.name, &["png", "jpg", "jpeg", "webp", "bmp", "gif"]) { continue; }
        let Some((n, _)) = f.name.file_name().and_then(|s| s.to_str()).and_then(|s| s.split_once('-')) else { continue };
        if n.len() != 2 || !n.bytes().all(|b| b.is_ascii_digit()) { continue; }
        let n = n.parse::<usize>().ok()?;
        if n > 0 { numbered.push((n, f)); }
    }
    numbered.sort_by_key(|(n, _)| *n);
    if !(2..=8).contains(&numbered.len()) || numbered.iter().enumerate().any(|(i,(n,_))|*n != i+1) { return None; }
    Some(numbered.into_iter().map(|(_, e)| e).collect())
}

pub fn relative_label(root: &Path, path: &Path) -> String {
    path.strip_prefix(root).unwrap_or(path).to_string_lossy().into_owned()
}

fn sort_named<T>(pairs: &mut [(String, T)]) {
    pairs.sort_by_cached_key(|(s,_)| (s.to_lowercase(), s.clone()));
}

/// Discover each accepted layered scene once; only a valid scene prunes its children.
/// Structural checks are cheap; callers can use the renderer's full validation.
pub fn scenes<F>(root: &Path, mut accept: F) -> Vec<(String, PathBuf)>
where F: FnMut(&Path) -> bool {
    let mut out = Vec::new();
    let _ = walk(root, "layered", |base, dir, files| {
        if scene_layers(files).is_some() && accept(dir) {
            let label = if base == dir { dir.file_name().unwrap_or_default().to_string_lossy().into_owned() }
                        else { relative_label(base, dir) };
            out.push((label, dir.to_owned()));
            false
        } else { true }
    });
    sort_named(&mut out);
    out
}

pub fn media(root: &Path, extensions: &[&str], kind: &'static str, layered: Option<&Path>)
    -> Result<Vec<(String, PathBuf)>, CatalogError> {
    let layered = layered.and_then(|p| p.canonicalize().ok());
    let mut unique = HashMap::<PathBuf, (bool, String)>::new();
    walk(root, kind, |base, dir, files| {
        // Ordinary numbered photo albums are still albums. Treat layer files as
        // private to the scene in the configured layered tree (including coincident
        // roots), or when its scene.json/explicit composite identifies it.
        let designated = layered.as_ref().is_some_and(|p| dir.starts_with(p))
            || files.iter().any(|f| f.name.file_name().and_then(|s| s.to_str())
                .is_some_and(|s| matches!(s, "scene.json" | "preview-composite.jpg" | "preview-composite.png")));
        if designated && scene_layers(files).is_some() { return false; }
        for f in files {
            if !extension(&f.name, extensions) { continue; }
            let label = relative_label(base, &f.name);
            let candidate = (!f.regular, label);
            let entry = unique.entry(f.actual.clone()).or_insert_with(|| candidate.clone());
            // A real filename wins over its aliases, then choose a stable alias.
            if candidate < *entry { *entry = candidate; }
        }
        true
    })?;
    let mut out: Vec<_> = unique.into_iter().map(|(p,(_,name))|(name,p)).collect();
    sort_named(&mut out);
    Ok(out)
}
