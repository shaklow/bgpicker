use std::fs;
use std::path::{Path, PathBuf};

use bgpicker_core::{file_url, prepare_image_thumbnail, CatalogBundle, CatalogEntry};
use bgpicker_gfx::layered::LayeredSceneSpec;

pub(crate) struct Scene {
    pub path: PathBuf,
    pub spec: LayeredSceneSpec,
    pub preview: PathBuf,
}

impl Scene {
    pub fn load(path: &Path) -> Result<Self, String> {
        let path = fs::canonicalize(path)
            .map_err(|e| format!("cannot open scene '{}': {e}", path.display()))?;
        let spec = LayeredSceneSpec::from_directory(&path).map_err(|e| e.to_string())?;
        let preview = spec.preview_path(&path);
        Ok(Self {
            path,
            spec,
            preview,
        })
    }

    /// Resolves a saved path from the old project layout or relative scene name against `layered_dir`.
    pub fn load_for_project(project: &Path, layered_dir: &Path, path: &Path) -> Result<Self, String> {
        let migrated = path
            .file_name()
            .and_then(|name| name.to_str())
            .and_then(|name| name.strip_prefix("layered-"))
            .filter(|name| !name.is_empty())
            .and_then(|name| {
                let root = project.canonicalize().ok()?;
                let parent = path.parent()?.canonicalize().ok()?;
                (root == parent).then(|| layered_dir.join(name))
            });
        if let Some(migrated) = migrated.filter(|path| path.is_dir()) {
            return Self::load(&migrated);
        }
        if !path.exists() && !path.is_absolute()
            && path.components().all(|part| matches!(part, std::path::Component::Normal(_))) {
            let direct = layered_dir.join(path);
            if direct.is_dir() {
                return Self::load(&direct);
            }
        }
        Self::load(path)
    }
}

/// Nested categories are traversed until a renderer-valid scene is found.
pub(crate) fn candidate_paths(layered_dir: &Path) -> Vec<PathBuf> {
    bgpicker_core::discovery::scenes(layered_dir, |p| LayeredSceneSpec::from_directory(p).is_ok())
        .into_iter().map(|(_,p)|p).collect()
}

pub(crate) fn build_catalog(layered_dir: &Path, cache_dir: &Path) -> CatalogBundle {
    let root = layered_dir.canonicalize().unwrap_or_else(|_| layered_dir.to_owned());
    let images = candidate_paths(&root)
        .into_iter()
        .filter_map(|path| {
            let scene = Scene::load(&path).ok()?;
            let file_name = if path == root { path.file_name()?.to_string_lossy().into_owned() }
                else { bgpicker_core::discovery::relative_label(&root, &path) };
            let file_url = file_url(&scene.preview);
            let thumbnail_url = prepare_image_thumbnail(&scene.preview, cache_dir)
                .map(|path| bgpicker_core::file_url(&path))
                .unwrap_or_else(|_| file_url.clone());
            Some(CatalogEntry {
                file_name,
                file_url,
                thumbnail_url,
                original_path: scene.path.to_string_lossy().into_owned(),
                thumbnail_error: None,
            })
        })
        .collect();
    CatalogBundle {
        images,
        videos: Vec::new(),
    }
}
