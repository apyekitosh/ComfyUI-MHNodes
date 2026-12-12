# Save Latent to Path

Saves the latent samples using **Save Latent + Preview**'s AV-capable file layout, with **no decoding, preview generation or preview file**. Accepts a plain image/video latent or ComfyUI NestedTensor audio-video latent. Returns **samples** unchanged.

## Inputs

- **samples**: the LATENT to save.
- **filename_prefix**: absolute destination path/prefix, or a relative prefix under ComfyUI output. The extension is `.latent`; a matching extension in the path is accepted.
- **exact_name**: false by default, retaining native `_00001_.latent` automatic numbering. True removes the generation counter.
- **overwrite**: false by default. Used only with exact_name. If an exact destination already exists, the new file goes to a unique ComfyUI temp folder and the console warns with its path. Both toggles must be true to replace an existing file.

## File contents

The first tensor is stored as `latent_tensor`, additional AV parts as `latent_tensor_part_1`, etc., with `latent_format_version_0`. Prompt/workflow metadata is embedded unless ComfyUI's metadata setting disables it. As in Save Latent + Preview, this saves sample tensors rather than noise masks or other runtime LATENT fields.

**Load Latent from Path** reads these files and restores all AV streams. Core's basic Load Latent only reads the first tensor. Numbered saves never overwrite existing files, including concurrent saves.

Actual saved paths appear in console output and execution history (`mh_saved_paths`). Normal latent saves do not keep a temporary preview copy; collision fallbacks remain in temp and are temporary. No new dependencies are added.
