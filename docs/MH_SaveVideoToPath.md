# Save Video to Path

Uses native **Save Video**, including its container/codec dynamic controls, automatic container selection, encoding options, metadata handling, preview and unchanged **video** output.

Use **filename_prefix** for an absolute destination such as `X:/Renders/shot/clip`. Relative paths retain native behavior under ComfyUI output. The selected container supplies the extension; a matching extension in the path is accepted.

- **exact_name** defaults to **false**: native automatic numbering, such as `clip_00001_.mp4`. **overwrite** is ignored.
- With **exact_name = true**, saves `clip.mp4`.
- **overwrite** defaults to **false**: an exact-name collision saves the new result to a unique **ComfyUI temp** folder, with a console warning listing the path.
- Replacing an existing file requires **both exact_name and overwrite to be true**.

The original VIDEO object passes through unchanged. Native previews use temporary copies of the saved media. Actual destination paths appear in the console and execution history (`mh_saved_paths`). The encoder stages locally, so allow space in ComfyUI output/temp even when your final destination is a network share. Temp collision fallbacks are temporary; retain them elsewhere if needed.

No global output directory or codecs are modified, and no new dependencies are added.
