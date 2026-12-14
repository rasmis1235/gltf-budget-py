"""GLB / glTF 2.0 container parser and geometry/texture inspector."""

from __future__ import annotations

import base64
import json
import struct
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from gltf_budget.images import inspect_image_bytes

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942
MAX_ASSET_BYTES = 128 * 1024 * 1024  # 128 MiB guard


class GltfParseError(ValueError):
    """Raised when a .glb or .gltf asset fails structural validation."""


@dataclass
class MeshStats:
    index: int
    name: str | None
    primitives: int
    triangles: int
    vertices: int
    instances: int = 0
    max_morph_targets: int = 0


@dataclass
class TextureStats:
    index: int
    name: str | None
    source: str
    mime_type: str | None
    format: str | None
    width: int | None
    height: int | None
    bytes_len: int | None
    power_of_two: bool | None
    estimated_gpu_bytes: int | None


@dataclass
class AssetStats:
    container: str
    file_bytes: int
    triangles: int
    unique_triangles: int
    vertices: int
    unique_vertices: int
    draw_calls: int
    meshes: int
    primitives: int
    materials: int
    textures: int
    max_texture_size: int
    texture_gpu_bytes: int
    nodes: int
    skins: int
    max_joints_per_skin: int
    max_morph_targets: int
    animations: int
    extensions_used: list[str]
    extensions_required: list[str]
    mesh_list: list[MeshStats] = field(default_factory=list)
    texture_list: list[TextureStats] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _decode_data_uri(uri: str) -> bytes | None:
    if not uri.startswith("data:") or "," not in uri:
        return None
    header, payload = uri[5:].split(",", 1)
    if ";base64" in header.lower():
        try:
            return base64.b64decode(payload, validate=True)
        except ValueError:
            return None
    return urllib.parse.unquote_to_bytes(payload)


def _data_uri_mime(uri: str) -> str | None:
    if not uri.startswith("data:"):
        return None
    meta = uri[5:].split(",", 1)[0]
    mime = meta.split(";", 1)[0].strip()
    return mime or None


def parse_glb(data: bytes) -> tuple[dict[str, Any], bytes | None]:
    if len(data) < 20:
        raise GltfParseError("GLB is too short")
    magic, version, declared = struct.unpack("<III", data[:12])
    if magic != GLB_MAGIC:
        raise GltfParseError("Not a GLB file (bad magic)")
    if version != 2:
        raise GltfParseError(f"Unsupported GLB version {version} (only 2 is supported)")
    if declared > len(data):
        raise GltfParseError(f"GLB is truncated: header says {declared} bytes, got {len(data)}")

    offset = 12
    json_obj: dict[str, Any] | None = None
    bin_chunk: bytes | None = None
    while offset + 8 <= declared:
        length, chunk_type = struct.unpack("<II", data[offset : offset + 8])
        start = offset + 8
        end = start + length
        if end > declared:
            raise GltfParseError("GLB chunk runs past end of file")
        chunk = data[start:end]
        if chunk_type == CHUNK_JSON and json_obj is None:
            json_obj = _parse_json_bytes(chunk)
        elif chunk_type == CHUNK_BIN and bin_chunk is None:
            bin_chunk = chunk
        offset = end + ((4 - (length % 4)) % 4)

    if json_obj is None:
        raise GltfParseError("GLB has no JSON chunk")
    return json_obj, bin_chunk


def _parse_json_bytes(raw: bytes) -> dict[str, Any]:
    text = raw.decode("utf-8-sig", errors="strict")
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GltfParseError(f"Invalid glTF JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise GltfParseError("Invalid glTF JSON: top level must be an object")
    return obj


def _primitive_counts(gltf: dict[str, Any], prim: dict[str, Any]) -> tuple[int, int]:
    accessors = gltf.get("accessors") or []
    attrs = prim.get("attributes") or {}
    pos_idx = attrs.get("POSITION")
    vertices = accessors[pos_idx].get("count", 0) if isinstance(pos_idx, int) and 0 <= pos_idx < len(accessors) else 0
    idx_acc = prim.get("indices")
    elements = accessors[idx_acc].get("count", 0) if isinstance(idx_acc, int) and 0 <= idx_acc < len(accessors) else vertices
    mode = prim.get("mode", 4)
    if mode == 4:
        triangles = elements // 3
    elif mode in {5, 6}:
        triangles = max(0, elements - 2)
    else:
        triangles = 0
    return int(triangles), int(vertices)


def _gpu_instance_count(gltf: dict[str, Any], ext: Any) -> int:
    if not isinstance(ext, dict):
        return 1
    attrs = ext.get("attributes")
    if not isinstance(attrs, dict):
        return 1
    accessors = gltf.get("accessors") or []
    for acc_idx in attrs.values():
        if isinstance(acc_idx, int) and 0 <= acc_idx < len(accessors):
            cnt = accessors[acc_idx].get("count")
            if isinstance(cnt, int):
                return max(0, cnt)
    return 1


def _scene_roots(gltf: dict[str, Any]) -> list[int]:
    scenes = gltf.get("scenes") or []
    if scenes:
        scene_idx = gltf.get("scene", 0)
        scene = scenes[scene_idx] if isinstance(scene_idx, int) and 0 <= scene_idx < len(scenes) else scenes[0]
        return [int(x) for x in (scene.get("nodes") or []) if isinstance(x, int)]
    nodes = gltf.get("nodes") or []
    children_set: set[int] = set()
    for n in nodes:
        for c in n.get("children") or []:
            if isinstance(c, int):
                children_set.add(c)
    return [i for i in range(len(nodes)) if i not in children_set]


def inspect_bytes(
    data: bytes,
    *,
    resolve_uri: Callable[[str], bytes | None] | None = None,
) -> AssetStats:
    """Parse raw .glb or .gltf bytes into AssetStats."""
    if len(data) >= 4 and struct.unpack("<I", data[:4])[0] == GLB_MAGIC:
        container = "glb"
        gltf, bin_chunk = parse_glb(data)
    else:
        container = "gltf"
        gltf, bin_chunk = _parse_json_bytes(data), None

    warnings: list[str] = []
    meshes_raw = gltf.get("meshes") or []
    nodes_raw = gltf.get("nodes") or []

    mesh_list: list[MeshStats] = []
    for idx, mesh in enumerate(meshes_raw):
        tris = 0
        verts = 0
        max_morph = 0
        prims = mesh.get("primitives") or []
        for prim in prims:
            t, v = _primitive_counts(gltf, prim)
            tris += t
            verts += v
            max_morph = max(max_morph, len(prim.get("targets") or []))
        mesh_list.append(
            MeshStats(
                index=idx,
                name=mesh.get("name"),
                primitives=len(prims),
                triangles=tris,
                vertices=verts,
                instances=0,
                max_morph_targets=max_morph,
            )
        )

    draw_calls = 0

    def walk(node_idx: int, visiting: set[int]) -> None:
        nonlocal draw_calls
        if node_idx in visiting:
            warnings.append(f"Node hierarchy has a cycle at node {node_idx}")
            return
        if not (0 <= node_idx < len(nodes_raw)):
            return
        node = nodes_raw[node_idx]
        mesh_idx = node.get("mesh")
        if isinstance(mesh_idx, int) and 0 <= mesh_idx < len(mesh_list):
            ms = mesh_list[mesh_idx]
            exts = node.get("extensions") or {}
            ms.instances += _gpu_instance_count(gltf, exts.get("EXT_mesh_gpu_instancing"))
            draw_calls += ms.primitives
        children = node.get("children") or []
        if children:
            visiting.add(node_idx)
            for c in children:
                if isinstance(c, int):
                    walk(c, visiting)
            visiting.remove(node_idx)

    for root_idx in _scene_roots(gltf):
        walk(root_idx, set())

    total_tris = sum(m.triangles * m.instances for m in mesh_list)
    total_verts = sum(m.vertices * m.instances for m in mesh_list)
    unique_tris = sum(m.triangles for m in mesh_list)
    unique_verts = sum(m.vertices for m in mesh_list)
    total_prims = sum(m.primitives for m in mesh_list)
    max_morph_targets = max((m.max_morph_targets for m in mesh_list), default=0)

    buffers_raw = gltf.get("buffers") or []
    buffer_views_raw = gltf.get("bufferViews") or []
    buf_cache: dict[int, bytes | None] = {}

    def get_buffer(buf_idx: int) -> bytes | None:
        if buf_idx in buf_cache:
            return buf_cache[buf_idx]
        buf_bytes: bytes | None = None
        if 0 <= buf_idx < len(buffers_raw):
            bdef = buffers_raw[buf_idx]
            uri = bdef.get("uri")
            if uri is None:
                if container == "glb" and buf_idx == 0:
                    buf_bytes = bin_chunk
            elif uri.startswith("data:"):
                buf_bytes = _decode_data_uri(uri)
            elif resolve_uri is not None:
                buf_bytes = resolve_uri(uri)
                if buf_bytes is None:
                    warnings.append(f'Buffer {buf_idx} ("{uri}") could not be loaded')
        buf_cache[buf_idx] = buf_bytes
        return buf_bytes

    def get_view(view_idx: int) -> bytes | None:
        if not (0 <= view_idx < len(buffer_views_raw)):
            return None
        view = buffer_views_raw[view_idx]
        buf = get_buffer(int(view.get("buffer", 0)))
        if buf is None:
            return None
        start = int(view.get("byteOffset", 0))
        end = start + int(view.get("byteLength", 0))
        if end > len(buf):
            return None
        return buf[start:end]

    texture_list: list[TextureStats] = []
    for idx, img in enumerate(gltf.get("images") or []):
        img_bytes: bytes | None = None
        source = "embedded"
        mime_type = img.get("mimeType")
        if "bufferView" in img and isinstance(img["bufferView"], int):
            img_bytes = get_view(img["bufferView"])
        elif isinstance(img.get("uri"), str):
            uri = img["uri"]
            if uri.startswith("data:"):
                img_bytes = _decode_data_uri(uri)
                mime_type = mime_type or _data_uri_mime(uri)
            else:
                source = uri
                if resolve_uri is not None:
                    img_bytes = resolve_uri(uri)
        info = inspect_image_bytes(img_bytes) if img_bytes else None
        if not img_bytes:
            warnings.append(f"Image {idx} ({img.get('name') or source}) could not be read; its size is unknown")
        elif info is None:
            warnings.append(f"Image {idx} ({img.get('name') or source}) has an unrecognised format; its size is unknown")
        texture_list.append(
            TextureStats(
                index=idx,
                name=img.get("name"),
                source=source,
                mime_type=mime_type,
                format=info.format if info else None,
                width=info.width if info else None,
                height=info.height if info else None,
                bytes_len=len(img_bytes) if img_bytes else None,
                power_of_two=info.is_power_of_two if info else None,
                estimated_gpu_bytes=info.estimated_gpu_bytes if info else None,
            )
        )

    max_tex_size = max((max(t.width, t.height) for t in texture_list if t.width is not None and t.height is not None), default=0)
    tex_gpu_bytes = sum(t.estimated_gpu_bytes or 0 for t in texture_list)
    max_joints = max((len(s.get("joints") or []) for s in (gltf.get("skins") or [])), default=0)

    return AssetStats(
        container=container,
        file_bytes=len(data),
        triangles=total_tris,
        unique_triangles=unique_tris,
        vertices=total_verts,
        unique_vertices=unique_verts,
        draw_calls=draw_calls,
        meshes=len(meshes_raw),
        primitives=total_prims,
        materials=len(gltf.get("materials") or []),
        textures=len(texture_list),
        max_texture_size=max_tex_size,
        texture_gpu_bytes=tex_gpu_bytes,
        nodes=len(nodes_raw),
        skins=len(gltf.get("skins") or []),
        max_joints_per_skin=max_joints,
        max_morph_targets=max_morph_targets,
        animations=len(gltf.get("animations") or []),
        extensions_used=list(gltf.get("extensionsUsed") or []),
        extensions_required=list(gltf.get("extensionsRequired") or []),
        mesh_list=mesh_list,
        texture_list=texture_list,
        warnings=warnings,
    )


def safe_uri_resolver(asset_dir: Path) -> Callable[[str], bytes | None]:
    """Resolve relative external buffers/images strictly inside asset_dir (blocks traversal/remote URLs)."""
    root = asset_dir.resolve()

    def _resolve(uri: str) -> bytes | None:
        if "\x00" in uri or "://" in uri or uri.startswith("//"):
            return None
        clean = urllib.parse.unquote(uri)
        cand = (root / clean).resolve()
        try:
            cand.relative_to(root)
        except ValueError:
            return None
        if not cand.is_file() or cand.is_symlink():
            return None
        if cand.stat().st_size > MAX_ASSET_BYTES:
            return None
        return cand.read_bytes()

    return _resolve


def inspect_file(path: Path) -> AssetStats:
    """Read and inspect a .glb or .gltf file safely from disk."""
    resolved = path.resolve()
    if "\x00" in str(path) or not resolved.is_file():
        raise FileNotFoundError(f"Asset file not found: {path}")
    if resolved.stat().st_size > MAX_ASSET_BYTES:
        raise GltfParseError(f"Asset exceeds 128 MiB safety limit: {resolved}")
    return inspect_bytes(resolved.read_bytes(), resolve_uri=safe_uri_resolver(resolved.parent))
