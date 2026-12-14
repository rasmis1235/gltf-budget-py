# gltf-budget (Python)

Zero-dependency pure-Python glTF 2.0 / `.glb` asset budget checker for Blender export hooks, Godot pipelines, and AI-3D asset validation.

Pure-Python sibling of the npm [`gltf-budget`](https://www.npmjs.com/package/gltf-budget) package.

## Presets

- `web-mobile`: 100k tris, 30 draw calls, 8 materials, 2048px textures, 64 MiB GPU texture memory, 5 MiB file size
- `web-desktop`: 500k tris, 100 draw calls, 24 materials, 4096px textures, 256 MiB GPU memory, 25 MiB file size
- `mobile-game`: 50k tris, 10 draw calls, 4 materials, 2048px PoT textures, 48 MiB GPU memory, 75 joints
- `vr-standalone`: 75k tris, 15 draw calls, 4 materials, 2048px PoT textures, 48 MiB GPU memory
- `pc-console`: 300k tris, 50 draw calls, 16 materials, 4096px PoT textures, 512 MiB GPU memory
- `roblox`: 20k tris per mesh, 1024px textures

## Usage

```bash
pip install gltf-budget

# Check a single asset or directory
gltf-budget assets/hero.glb --preset web-mobile
gltf-budget public/models --preset mobile-game --json

# Compare two presets or load gltf-budget.config.json automatically
gltf-budget models/ --config gltf-budget.config.json
```
