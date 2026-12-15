# ComfyUI-MHNodes

Simple, general-purpose custom nodes for ComfyUI, built on the V3 node API
(`comfy_api.latest`).

## Nodes

| Node | Category | What it does |
| --- | --- | --- |
| **Save Image Sequence** | `MHNodes/image` | Saves numbered images to an arbitrary path, including 16-bit PNG/TIFF and 16/32-bit float EXR or 32-bit float TIFF. |
| **Save Image to Path** | `MHNodes/image` | Native Save Image (Advanced) formats and metadata, with arbitrary destinations and protected exact names. |
| **Save Video to Path** | `MHNodes/video` | Native Save Video codecs and containers, with arbitrary destinations and protected exact names. |
| **Save 3D to Path** | `MHNodes/3d` | Native Save 3D (Advanced) file and viewport behavior, with arbitrary destinations. |
| **Save Splat to Path** | `MHNodes/3d` | Native Save Splat file and viewport behavior, with arbitrary destinations. |
| **Save Audio to Path** | `MHNodes/audio` | Native Save Audio (Advanced) formats and metadata, with arbitrary destinations. |
| **Save Latent to Path** | `MHNodes/latent` | Saves plain or joint AV latent samples without previews, with arbitrary destinations. |
| **Linear Gradient from Coords** | `MHNodes/generate` | Generates a black-to-white linear gradient defined by two points. |
| **Crop Image and Mask** | `MHNodes/image` | Crops an image and/or a mask to a fixed size by alignment and offset, returning paste coordinates. |
| **Composite Image Masked** | `MHNodes/image` | Pastes a foreground onto a background with separate canvas-space and foreground-space masks. |
| **Depth to Normal** | `MHNodes/image` | Creates RGB normal maps from depth gradients, with strength, depth inversion and green-channel flip. Pure torch. |
| **Empty Mask** | `MHNodes/mask` | Solid-value mask with a batch size, which the core node lacks. |
| **Blockify Mask to H3 Grid** | `MHNodes/mask` | Snaps a mask onto MiniMax H3's latent grid in space and time, to stop moving masks bleeding. |
| **Mask Track Crop** | `MHNodes/mask` | Cuts a fixed-size window that follows an animated mask, with gap filling and path smoothing. |
| **Mask Track Stitch** | `MHNodes/mask` | Pastes processed crops back into the original frames, with fades and resolution matching. |
| **Trail Masks** | `MHNodes/mask` | Merges each mask frame with the previous N, optionally fading, for motion trails. |
| **Erode / Dilate (RGB)** | `MHNodes/image` | Per-channel morphology: dilate, erode, open, close. Pure torch. |
| **Any to Pipe** | `MHNodes/pipe` | Bundles up to 5 connections of any type into one link. Nestable. |
| **Pipe to Any** | `MHNodes/pipe` | Unpacks a pipe back into its 5 values. |
| **Image/Mask from Batch** | `MHNodes/batch` | Slices a run of frames out of an image and/or mask batch. |
| **Image/Mask from Tail** | `MHNodes/batch` | The same, counted from the end of the batch, with an optional reverse. |
| **Pad Frame Count** | `MHNodes/batch` | Rounds a batch up to a frame count Wan/LTXV/Minimax accepts. |
| **Pad Frame Count (Advanced)** | `MHNodes/batch` | The same, with solid-colour fill for the added frames. |
| **Any List** | `MHNodes/utils` | Collects up to 100 inputs of one type into a list, to run what follows once per item. |
| **Any Plot** | `MHNodes/utils` | Expands two lists into every combination, as the cells of a grid. |
| **List Size** | `MHNodes/utils` | How many items a list has. |
| **Quick Math** | `MHNodes/utils` | One small operation on one or two numbers, in a three-row node. |
| **Execution Flow Controller** | `MHNodes/utils` | Passes two values through unchanged, to force the order nodes run in. |
| **Model Compatible Int** | `MHNodes/utils` | Rounds a resolution or frame count onto a model's grid, with the latent count. |
| **Add Latent Guide for MiniMax H3** | `MHNodes/minimax` | Guides a new take with the end of a previous one, straight from its latent. |
| **MiniMax H3 Latent Info** | `MHNodes/minimax` | Reports pixel width, height, frames and seconds, displayed beside the output sockets. |
| **Add Audio to H3 Latent** | `MHNodes/minimax` | Adds missing audio or pads a short H3 audio stream, preserving existing samples and masks. |
| **Extend MiniMax H3 Latent** | `MHNodes/minimax` | Continues a take by masking: keeps its tail fixed, generates the frames after it. |
| **Refine MiniMax H3 Latent** | `MHNodes/minimax` | Replaces an existing continuation's overlap with the refined previous tail, masking it for a second pass. |
| **Extend H3 Latent Advanced** | `MHNodes/minimax` | Extend to either side or both: fills before, after, or the gap between two clips. |
| **Join H3 Latents Advanced** | `MHNodes/minimax` | Puts an advanced extend back between the clips it was made from. |
| **Join MiniMax H3 Latents** | `MHNodes/minimax` | Joins a take and its continuation into one latent, cut on a reel boundary. |
| **Split H3 Latent to List** | `MHNodes/minimax` | Splits an H3 latent into overlapping clips with a preview picker and one caption per clip. |
| **Merge H3 Latent List** | `MHNodes/minimax` | Reassembles the processed clips in order using the split node's segment map. Later clips supply the overlap. |
| **Load Video - Input** | `MHNodes/video` | Loads a range of frames + audio from an input video. Previews only that range. |
| **Load Video - Path** | `MHNodes/video` | The same, from any path on disk; ProRes and the like get a preview copy. |
| **Load Images - Path** | `MHNodes/video` | Loads an image sequence from a folder, in name order, with the same range preview. |
| **Load Image - Path** | `MHNodes/image` | Load Image from any path on disk: the picture and its alpha mask, nothing copied to `input`. |
| **Load Mask - Path** | `MHNodes/mask` | Load Image (as Mask) from any path on disk: one channel as a mask. |
| **Load Audio - Path** | `MHNodes/audio` | Load Audio from any path on disk, including a video's audio. |
| **Load Mesh - Path** | `MHNodes/3d` | A GLB, GLTF, OBJ or STL from any path on disk, as an editable MESH and as a 3D file. |
| **Load Video File - Path** | `MHNodes/video` | Load Video from any path on disk: the VIDEO object, for nodes that take one. |
| **Video Preview** | `MHNodes/video` | Plays an image batch as video, with optional audio. No VIDEO object needed. |
| **Save Latent + Preview** | `MHNodes/latent` | Saves a latent with a fast visual preview beside it. |
| **VAE Decode Full Directory** | `MHNodes/latent` | Decodes every saved latent in a folder to mp4s or PNG sequences + mp3, skipping any that fail. |
| **Load Latent + Preview** | `MHNodes/latent` | Picks a saved latent by looking at its preview. |
| **Load Latent from Path** | `MHNodes/latent` | Loads a saved latent from an absolute path on the Comfy server, without a preview. Supports plain and joint audio-video latents. |

Per-node documentation lives in [`docs/`](docs).

### Caption and reassemble H3 segments

Connect an H3 latent to **Split H3 Latent to List** and click **Load segments**. Set the
clip length to 22, 39, 56, … frames and the overlap to 5, 22, 39, … frames, with overlap
below the clip length. The last clip ends at the source's last frame.

Choose a segment to edit its caption. Connect the H3 video VAE to use **Preview segment**
and optionally the H3 audio VAE to hear the clip. **Decode all** prepares every missing
preview. Selecting a clip with a preview plays its cached file from ComfyUI's temp folder.
Captions save with the workflow and the `captions` list matches the `latents` list, including
blank captions.

Connect `segment_map` directly to **Merge H3 Latent List**. Feed the processed `latents`
to Merge in the original order, with the same clip lengths and audio layout. Merge uses
the later clip at each overlap.

## Installation

Clone into your ComfyUI `custom_nodes` directory and restart ComfyUI:

```bash
git clone https://github.com/apyekitosh/ComfyUI-MHNodes
```

No extra dependencies — everything used ships with ComfyUI.

## Requirements

ComfyUI with the V3 node API (`comfy_api.latest`), i.e. reasonably recent.
Developed against ComfyUI 0.8.2.

## Layout

```
ComfyUI-MHNodes/
  __init__.py        # ComfyExtension + comfy_entrypoint()
  nodes/
    __init__.py      # re-exports every node class
    batch.py         # batch slicing
    batch_decode.py  # decode a folder of latents
    composite.py     # compositing
    crop.py          # cropping
    depth_normal.py  # screen-space depth-to-normal conversion
    flow.py          # execution order
    gradient.py      # generators
    image_io.py      # file I/O
    mask_ops.py      # mask batch operations
    mask_grid.py     # snap a mask onto H3's latent grid
    mask_track.py    # crop that follows a mask, and stitch back
    math_ops.py      # quick arithmetic
    minimax_h3.py    # MiniMax H3 continuation: latent guide, extend, refine, join
    model_int.py     # rounding onto a model's grid
    morphology.py    # erode/dilate
    padding.py       # frame-count padding
    path_loaders.py  # image, mask, audio and mesh loaders that read any path
    path_savers.py   # native save behavior with arbitrary destinations and overwrite protection
    latent_io.py     # save/load latents with previews
    lists.py         # lists for per-item execution
    pipe.py          # bundle/unbundle connections
    video.py         # video preview/save straight from image batches
    utils.py         # shared tensor/PIL helpers
  latent_store.py    # paired latent/preview storage + discard route
  video_store.py     # video probing, preview copies, preview routes
  js/                # frontend extension
  docs/              # per-node help pages (filename == node_id)
```

To add a node: define it in a module under `nodes/`, export it from
`nodes/__init__.py`, and add it to `get_node_list()` in `__init__.py`.

## Conventions

- **`node_id`** is `MH_<NodeName>`, e.g. `MH_SaveImageSequence`. This is the
  globally unique key ComfyUI stores in saved workflows — never change it after
  a node ships; change `display_name` instead.
- **`display_name`** is the human-readable name, spaced and capitalized.
- **`category`** is `MHNodes/<group>`, e.g. `MHNodes/image`.
- Each node gets a help page at `docs/<node_id>.md` — the filename must match
  the `node_id` exactly for ComfyUI to find it.

## License

MIT
