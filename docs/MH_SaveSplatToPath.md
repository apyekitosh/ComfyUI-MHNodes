# Save Splat to Path

Uses native **Save Splat** with the same splat File3D input types, viewport inputs, camera/placement overrides, render-size controls, and five passthrough outputs. Its installed core viewer extension is reused.

**filename_prefix** accepts absolute destinations outside ComfyUI output, or native relative prefixes under output. The upstream file supplies its format, such as PLY, SPLAT, SPZ or KSPLAT; a matching extension in the prefix is accepted. The node copies the file without format conversion.

- **exact_name = false** (default): automatic native numbering; **overwrite** is ignored.
- **exact_name = true**: save the literal filename without a generation counter.
- **overwrite = false** (default): if the exact destination exists, save the new result to a unique ComfyUI temp folder and log its path.
- Both **exact_name** and **overwrite** must be **true** to replace an existing destination.

The viewer uses a temporary copy; permanent destination paths are logged and recorded in execution history (`mh_saved_paths`). Allow local staging/preview space. Temp previews and collision fallbacks are temporary and should be retained elsewhere if needed. No new dependencies are added.
