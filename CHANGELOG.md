# Changelog

## 0.1.0 - 2026-12-14

- Initial pure-Python release of `gltf-budget` (zero runtime dependencies).
- Parses GLB binary containers and `.gltf` JSON assets safely, inspects triangle/vertex/draw-call/material/skin/animation counts, and reads PNG/JPEG/WebP/KTX2 texture headers directly.
- Ships parity presets (`web-mobile`, `web-desktop`, `mobile-game`, `vr-standalone`, `pc-console`, `roblox`), `gltf-budget.config.json` loading, and text/JSON output.
