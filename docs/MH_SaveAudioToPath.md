# Save Audio to Path

Uses native **Save Audio (Advanced)** with the same **audio**, **filename_prefix** and dynamic **format** inputs, plus the two filename controls below. Format and quality options, Opus resampling, metadata, audio previews and the unchanged **audio** output follow native ComfyUI behavior.

**filename_prefix** accepts an absolute destination outside ComfyUI output. Relative prefixes retain native behavior under output. The format owns the extension; a matching extension in the path is accepted too.

- **exact_name = false** (default): automatic numbering. **overwrite** is ignored.
- **exact_name = true**: no generation counter.
- **overwrite = false** (default): any existing exact-name destination sends the whole new batch to a unique ComfyUI temp folder, with a console warning listing its paths.
- Only **exact_name = true AND overwrite = true** replaces files.

In exact mode, multi-item batches use the literal name first and `_batch_00001`, `_batch_00002`, etc. afterward. `%batch_num%` in the prefix provides explicit batch names instead.

Native audio players use temporary copies of the saved media. Actual saved paths appear in the console and execution history (`mh_saved_paths`). Allow local staging/preview space; temp files and collision fallbacks are temporary. No new dependencies are added.
