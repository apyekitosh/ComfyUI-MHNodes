# Load Image - Path

Loads a picture from any path on disk, the same as core **Load Image** but without copying it into ComfyUI's `input` folder.

## Inputs
- **path**: full path to the picture. A path pasted with quotes around it, as Windows' *Copy as path* gives, works as is. Network paths (`\server\share\…`) work too.

## Outputs
- **image**: the picture, exactly as Load Image gives it: rotated by its EXIF orientation, RGB, 0–1. An animated file gives every frame of the first frame's size.
- **mask**: its transparency, inverted as in Load Image (1 where transparent). A picture without transparency gives an empty 64×64 mask, also as Load Image does.

## Notes
- The file is re-read when it changes on disk, even at the same path. Until then the result stays cached, so a repeated run with the same file skips everything it feeds.
- Nothing is copied anywhere, so `input` doesn't grow and its file list stays quick to refresh.
- No preview on the node: it's meant for workflows that are sent to ComfyUI rather than built by hand.
