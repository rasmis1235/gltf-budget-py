"""Unit, GLB/PNG parsing, CLI, and security tests for pure-Python gltf-budget."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC_DIR))

from gltf_budget.budget import check_budget, resolve_budget
from gltf_budget.parser import GltfParseError, inspect_bytes, inspect_file, safe_uri_resolver


def _make_png(width: int, height: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4s", 13, b"IHDR") + ihdr + b"\x00\x00\x00\x00"


def _make_glb(triangles: int = 2, png_dims: tuple[int, int] | None = None) -> bytes:
    vert_count = triangles * 3
    pos_bytes = b"\x00" * (vert_count * 12)
    bin_parts = [pos_bytes]
    buffer_views = [{"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes)}]
    images = []

    if png_dims is not None:
        png = _make_png(*png_dims)
        img_offset = len(pos_bytes)
        bin_parts.append(png)
        buffer_views.append({"buffer": 0, "byteOffset": img_offset, "byteLength": len(png)})
        images.append({"bufferView": 1, "mimeType": "image/png", "name": "albedo"})

    bin_blob = b"".join(bin_parts)
    bin_pad = (4 - (len(bin_blob) % 4)) % 4
    bin_chunk = bin_blob + (b"\x00" * bin_pad)

    gltf: dict[str, object] = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_blob)}],
        "bufferViews": buffer_views,
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": vert_count, "type": "VEC3"}],
        "meshes": [{"name": "Hero", "primitives": [{"attributes": {"POSITION": 0}, "mode": 4}]}],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    if images:
        gltf["images"] = images

    json_raw = json.dumps(gltf).encode("utf-8")
    json_pad = (4 - (len(json_raw) % 4)) % 4
    json_chunk = json_raw + (b" " * json_pad)

    total_len = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    c1 = struct.pack("<II", len(json_chunk), 0x4E4F534A) + json_chunk
    c2 = struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk
    return header + c1 + c2


class TestGltfBudgetPy(unittest.TestCase):
    def test_parses_glb_triangles_and_embedded_png_budget(self) -> None:
        glb = _make_glb(triangles=120, png_dims=(300, 300))
        stats = inspect_bytes(glb)
        self.assertEqual(stats.triangles, 120)
        self.assertEqual(stats.draw_calls, 1)
        self.assertEqual(stats.max_texture_size, 300)

        res_mobile_game = check_budget(stats, resolve_budget("mobile-game"))
        self.assertFalse(res_mobile_game.passed)
        self.assertEqual({v.rule for v in res_mobile_game.violations}, {"requirePowerOfTwoTextures"})

        glb_heavy = _make_glb(triangles=25_000)
        res_roblox = check_budget(inspect_bytes(glb_heavy), resolve_budget("roblox"))
        self.assertFalse(res_roblox.passed)
        self.assertEqual(res_roblox.violations[0].rule, "maxTrianglesPerMesh")

    def test_blocks_uri_traversal_and_rejects_corrupt_glb(self) -> None:
        with tempfile.TemporaryDirectory() as outer:
            root = Path(outer) / "assets"
            root.mkdir()
            (Path(outer) / "secret.png").write_bytes(_make_png(512, 512))
            resolver = safe_uri_resolver(root)
            self.assertIsNone(resolver("../secret.png"))
            self.assertIsNone(resolver("https://example.com/tex.png"))

        with self.assertRaises(GltfParseError):
            inspect_bytes(b"glTF\x02\x00\x00\x00\xff\xff\x00\x00        ")

    def test_cli_json_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok_glb = root / "ok.glb"
            ok_glb.write_bytes(_make_glb(triangles=10, png_dims=(512, 512)))
            env = {**os.environ, "PYTHONPATH": str(SRC_DIR)}

            r_ok = subprocess.run(
                [sys.executable, "-m", "gltf_budget", str(ok_glb), "--preset", "web-mobile", "--json"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(r_ok.returncode, 0, msg=r_ok.stderr)
            payload = json.loads(r_ok.stdout)
            self.assertTrue(payload["passed"])
            self.assertEqual(payload["results"][0]["stats"]["triangles"], 10)

            heavy = root / "heavy.glb"
            heavy.write_bytes(_make_glb(triangles=25_000))
            r_fail = subprocess.run(
                [sys.executable, "-m", "gltf_budget", str(heavy), "--preset", "roblox", "--json"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(r_fail.returncode, 1)


if __name__ == "__main__":
    unittest.main()
