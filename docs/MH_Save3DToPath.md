# Save 3D to Path

Uses native **Save 3D (Advanced)**. All native inputs remain: **model_3d**, **filename_prefix**, **viewport_state**, optional **model_3d_info** / **camera_info**, and **width** / **height**. The native five outputs and viewport behavior are preserved. The upstream File3D supplies the file format; this node does not convert it.

**filename_prefix** accepts an absolute path outside ComfyUI output. Relative paths retain native behavior. A matching filename extension is accepted.

- **exact_name = false** (default): native numbered names such as `model_00001.glb`; **overwrite** is ignored.
- **exact_name = true**: use `model.glb`.
- **overwrite = false** (default): exact-name collisions save the new model in a unique ComfyUI temp folder and log a warning with its path.
- Only **exact_name = true AND overwrite = true** replaces an existing destination.

The model's bytes and native passthrough outputs are preserved. The viewer loads a temp copy so files outside ComfyUI output can still be displayed. Camera, placement and render-size handling reuse the installed core viewer extension. Destination paths are logged and included in execution history as `mh_saved_paths`.

As with native Save 3D (Advanced), File3D.save_to determines how the upstream file is saved; this does not add conversion or external-resource packaging. Temp previews and collision fallbacks require local space and are temporary. No new dependencies are added.
