# Save Image to Path

Uses native **Save Image (Advanced)** to encode the images. It keeps the installed ComfyUI version's format controls, bit depths, colorspaces, PNG channel selection, AVIF animation options, metadata behavior and unchanged **images** output.

**filename_prefix** accepts an absolute path outside ComfyUI output, for example `X:/Renders/shot/image`. Relative prefixes still resolve under ComfyUI output. Native formatting tokens work as usual. The chosen format supplies the extension; including a matching extension is accepted too.

## Filename controls

- **exact_name = false** (default): native automatic numbering, such as `image_00001.png`. Existing files are never replaced. **overwrite** is ignored in this mode.
- **exact_name = true, overwrite = false** (default): saves `image.png`. If any destination already exists, the whole batch is saved in a unique ComfyUI temp folder instead, and a warning in the console lists its paths. This does not skip or discard the new generation.
- **exact_name = true, overwrite = true**: replaces existing destination files with the newly encoded files.

In exact mode a multi-file batch uses the literal name for the first image, then `_batch_00001`, `_batch_00002`, etc. Use `%batch_num%` in the prefix for your own batch names. Animated AVIF is a single file, just as in the native node.

## Previews and compatibility

Native image previews remain available through temporary copies. Normal saves publish to your destination; previews are stored in ComfyUI temp, not as extra permanent output files. Large media therefore need local staging/preview space as well as destination space. Actual saved paths are logged and included in execution history as `mh_saved_paths`; `mh_saved_to_temp` indicates a collision fallback. Temp files are temporary and should be copied elsewhere if you need to retain them.

No global output-directory setting is changed. Files are fully encoded before publication; a failed encode cannot destroy an existing destination. Numbered saves reserve names exclusively so concurrent saves do not overwrite each other.

Native format options follow the installed ComfyUI version. This node does not add TIFF or other formats absent from native Save Image (Advanced); use **Save Image Sequence** for its additional TIFF support. No new dependencies are installed.
