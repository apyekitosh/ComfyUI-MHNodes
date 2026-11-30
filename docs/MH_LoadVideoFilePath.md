# Load Video File - Path

Loads a video from any path on disk as a VIDEO, the same as core **Load Video** but without ComfyUI's `input` folder.

## Inputs
- **path**: full path to the video. Quoted and network paths work.

## Outputs
- **video**: the VIDEO object, exactly as Load Video gives it, for nodes that take one (Get Video Components, Save Video, model nodes with a video input).

## Notes
- Nothing is decoded here: the nodes that use the VIDEO read the frames they need.
- For frames and audio as an image batch, with a frame range and a preview, use [Load Video - Path](MH_LoadVideoPath.md).
- Re-read when the file changes on disk; cached until then.
