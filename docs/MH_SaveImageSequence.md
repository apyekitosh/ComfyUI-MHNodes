# Save Image Sequence

Saves an image batch to an arbitrary filesystem path, outside of ComfyUI's `output` directory.

## Inputs
- **image**: image or image batch to save.
- **path**: output file path stem, *without* extension or index. Relative paths resolve against the ComfyUI working directory. Missing parent directories are created. If you do type a known extension here it is stripped and replaced by the **filetype** widget.
- **filetype**: output format — `png`, `jpg`, `jpeg`, `webp`, `tiff`, `bmp` or `exr`.
- **start_index**: index given to the first image of the batch. Raise it between runs to append to an existing sequence instead of overwriting it.
- **index_padding**: zero-padding width for the index suffix. `5` gives `image-00000.png`; `0` gives `image-0.png`.
- **overwrite**: when off, files that already exist are skipped instead of being replaced.
- **bit_depth**: `auto`, `8-bit`, `16-bit`, or `32-bit float`. Auto keeps existing formats at 8-bit and uses half-float for EXR. Unsupported combinations raise an error before any frames are written.
- **exr_colorspace**: EXR input colorspace. `sRGB` converts the input to scene-linear Rec.709, matching native Save Image (Advanced). `linear` writes existing linear Rec.709 values unchanged; `linear ACEScg` preserves ACEScg values and tags the matching gamut. This setting does not affect other formats. For depth, normals and other numerical maps, choose `linear` to preserve values in EXR.

## Format support

| Format | Bit depths | Range |
| --- | --- | --- |
| PNG | 8-bit, 16-bit integer | Clamped to 0–1 and quantized |
| EXR | 16-bit float (half), 32-bit float | Preserves extended values after the selected colorspace conversion |
| TIFF | 8-bit, 16-bit integer, 32-bit float | Integer output clamps to 0–1; float output preserves input values |
| JPG / JPEG, WebP, BMP | 8-bit | Clamped to 0–1 and quantized |

PNG, EXR and TIFF support grayscale, RGB and RGBA. `16-bit` means integer for PNG/TIFF and half-float for EXR. TIFF half-float is not offered. High-depth TIFF uses uncompressed, single-strip files with straight alpha; individual frames must fit classic TIFF's 4 GiB limit. Float TIFF pixels are written without colorspace conversion or color-profile tagging.

## Outputs
- **paths**: newline-separated list of the files actually written (empty if everything was skipped).

## Notes
- Every image gets a `-<index>` suffix inserted before the extension, including a batch of one — so a 1-frame render and a 30-frame render produce consistently named files.
- The index is `start_index` plus the position within the batch. With `start_index` left at 0 every run overwrites the same files; raise it by the previous batch size to continue a sequence across runs.
- PNG and EXR embed the prompt and workflow metadata. EXR also records the selected linear color gamut. Other formats do not embed workflow metadata.
- RGBA input is flattened to RGB for `jpg`, `jpeg` and `bmp`, which cannot carry an alpha channel.
- Higher output bit depth retains available input precision; it cannot restore detail already lost in an 8-bit source. Existing workflows keep their original defaults and widget order.
- No new dependencies: PNG/EXR use ComfyUI's native encoder; high-depth TIFF uses Pillow's TIFF directory writer and raw tensor samples.
