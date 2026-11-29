# Load Mesh - Path

Loads a 3D model from any path on disk, without ComfyUI's `input` folder: the editable mesh for the mesh-processing nodes, and the file itself for the nodes that take a 3D file.

## Inputs
- **path**: full path to a `.glb`, `.gltf`, `.obj` or `.stl`. Quoted and network paths work.

## Outputs
- **mesh**: the MESH, exactly as core **Get 3D Components** makes it: every part merged with its transforms applied, UVs, normals, tangents, vertex colours and the first material's textures where the file has them.
- **model_3d**: the file, as core **Load 3D** gives it, for nodes that take a 3D file (preview, conversion).

## Notes
- FBX and USDZ aren't read; convert them to GLB first.
- Re-read when the file changes on disk; cached until then. A `.gltf` with separate `.bin` or texture files is re-read only when the `.gltf` itself changes.
