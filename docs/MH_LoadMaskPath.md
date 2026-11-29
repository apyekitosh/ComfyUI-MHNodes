# Load Mask - Path

Loads one channel of a picture from any path on disk as a mask, the same as core **Load Image (as Mask)** but without ComfyUI's `input` folder.

## Inputs
- **path**: full path to the picture. Quoted and network paths work.
- **channel**: the channel that becomes the mask.
  - **alpha**: the transparency, inverted as in the core node (1 where transparent). Empty when the picture has none.
  - **red**, **green**, **blue**: that colour channel as is, 0–1. A greyscale picture gives the same values for all three.

## Outputs
- **mask**: the mask, at the picture's size (after EXIF rotation).

## Notes
- For the picture and its alpha mask together, use [Load Image - Path](MH_LoadImagePath.md).
- Re-read when the file changes on disk; cached until then.
