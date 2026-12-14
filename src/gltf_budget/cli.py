"""Command-line interface for pure-Python gltf-budget."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from gltf_budget import __version__
from gltf_budget.budget import MIB, PRESETS, check_budget, resolve_budget
from gltf_budget.parser import GltfParseError, inspect_file

SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "dist", "build"})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gltf-budget",
        description="Check .glb/.gltf 3D assets against performance budgets.",
    )
    parser.add_argument("targets", nargs="*", default=["."], help="Files or directories to check.")
    parser.add_argument(
        "--preset",
        choices=tuple(PRESETS.keys()),
        default=None,
        help="Built-in preset profile (default: web-mobile when no config is found).",
    )
    parser.add_argument("--config", default=None, help="Path to gltf-budget.config.json.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    parser.add_argument("--version", action="version", version=f"gltf-budget {__version__}")
    return parser


def _find_assets(targets: list[str]) -> list[Path]:
    assets: list[Path] = []
    for raw in targets:
        if "\x00" in raw:
            raise ValueError("Path contains null byte")
        p = Path(raw).resolve()
        if not p.exists():
            raise FileNotFoundError(f"Target not found: {raw}")
        if p.is_file():
            if p.suffix.lower() in {".glb", ".gltf"}:
                assets.append(p)
            continue
        for dirpath, dirnames, filenames in os.walk(p, followlinks=False):
            cur = Path(dirpath)
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not (cur / d).is_symlink())
            for fn in sorted(filenames):
                fp = cur / fn
                if not fp.is_symlink() and fp.suffix.lower() in {".glb", ".gltf"}:
                    assets.append(fp)
    return sorted(dict.fromkeys(assets), key=lambda item: item.as_posix())


def _load_config(config_arg: str | None) -> tuple[str | None, dict[str, Any]]:
    cfg_path = Path(config_arg).resolve() if config_arg else Path("gltf-budget.config.json").resolve()
    if config_arg and not cfg_path.is_file():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")
    if not cfg_path.is_file():
        return None, {}
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("gltf-budget config must be a JSON object")
    preset = data.get("preset")
    budget = data.get("budget") or {k: v for k, v in data.items() if k != "preset"}
    return preset, dict(budget)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        cfg_preset, cfg_budget = _load_config(args.config)
        effective_preset = args.preset or cfg_preset or ("web-mobile" if not cfg_budget else None)
        budget = resolve_budget(effective_preset, cfg_budget)
        assets = _find_assets(args.targets)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"gltf-budget error: {exc}", file=sys.stderr)
        return 2

    if not assets:
        if args.json:
            print(json.dumps({"passed": True, "results": []}, indent=2))
        else:
            print("No .glb or .gltf files found.")
        return 0

    cwd = Path.cwd().resolve()
    results_json: list[dict[str, Any]] = []
    all_passed = True

    for asset in assets:
        try:
            rel = asset.relative_to(cwd).as_posix()
        except ValueError:
            rel = asset.name
        try:
            stats = inspect_file(asset)
        except GltfParseError as exc:
            print(f"gltf-budget parse error in {rel}: {exc}", file=sys.stderr)
            return 2
        res = check_budget(stats, budget)
        if not res.passed:
            all_passed = False

        if args.json:
            results_json.append(
                {
                    "file": rel,
                    "pass": res.passed,
                    "violations": [
                        {
                            "rule": v.rule,
                            "actual": v.actual,
                            "limit": v.limit,
                            **({"subject": v.subject} if v.subject else {}),
                            "message": v.message,
                        }
                        for v in res.violations
                    ],
                    "warnings": res.warnings,
                    "stats": {
                        "triangles": stats.triangles,
                        "vertices": stats.vertices,
                        "drawCalls": stats.draw_calls,
                        "materials": stats.materials,
                        "textures": stats.textures,
                        "maxTextureSize": stats.max_texture_size,
                        "textureGpuBytes": stats.texture_gpu_bytes,
                        "fileBytes": stats.file_bytes,
                    },
                }
            )
        else:
            status = "PASS" if res.passed else "FAIL"
            print(
                f"{status} {rel}: {stats.triangles:,} tris, {stats.draw_calls} draw calls, "
                f"{stats.materials} materials, {stats.texture_gpu_bytes / MIB:.2f} MiB GPU"
            )
            for v in res.violations:
                print(f"  x {v.message}")

    if args.json:
        print(json.dumps({"passed": all_passed, "results": results_json}, indent=2))

    return 0 if all_passed else 1
