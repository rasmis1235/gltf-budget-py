"""Budget presets and rule evaluator matching npm gltf-budget."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from gltf_budget.parser import AssetStats

MIB = 1024 * 1024

PRESETS: dict[str, dict[str, Any]] = {
    "web-mobile": {
        "maxTriangles": 100_000,
        "maxDrawCalls": 30,
        "maxMaterials": 8,
        "maxTextureSize": 2048,
        "maxTextureMemoryMB": 64,
        "maxFileSizeMB": 5,
    },
    "web-desktop": {
        "maxTriangles": 500_000,
        "maxDrawCalls": 100,
        "maxMaterials": 24,
        "maxTextureSize": 4096,
        "maxTextureMemoryMB": 256,
        "maxFileSizeMB": 25,
    },
    "mobile-game": {
        "maxTriangles": 50_000,
        "maxDrawCalls": 10,
        "maxMaterials": 4,
        "maxTextureSize": 2048,
        "requirePowerOfTwoTextures": True,
        "maxTextureMemoryMB": 48,
        "maxJointsPerSkin": 75,
    },
    "vr-standalone": {
        "maxTriangles": 75_000,
        "maxDrawCalls": 15,
        "maxMaterials": 4,
        "maxTextureSize": 2048,
        "requirePowerOfTwoTextures": True,
        "maxTextureMemoryMB": 48,
    },
    "pc-console": {
        "maxTriangles": 300_000,
        "maxDrawCalls": 50,
        "maxMaterials": 16,
        "maxTextureSize": 4096,
        "requirePowerOfTwoTextures": True,
        "maxTextureMemoryMB": 512,
    },
    "roblox": {
        "maxTrianglesPerMesh": 20_000,
        "maxTextureSize": 1024,
    },
}


@dataclass(frozen=True)
class BudgetViolation:
    rule: str
    actual: int | float | str
    limit: int | float | bool | str
    message: str
    subject: str | None = None


@dataclass(frozen=True)
class BudgetResult:
    passed: bool
    violations: list[BudgetViolation]
    warnings: list[str]
    budget: dict[str, Any]
    stats: AssetStats


def resolve_budget(preset: str | None = None, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge preset rules with optional explicit budget overrides."""
    base: dict[str, Any] = {}
    if preset is not None:
        if preset not in PRESETS:
            available = ", ".join(PRESETS.keys())
            raise ValueError(f'Unknown preset "{preset}". Available: {available}')
        base.update(PRESETS[preset])
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                base[k] = v
    return base


def _fmt_num(val: int | float) -> str:
    if isinstance(val, int) or val.is_integer():
        return f"{int(val):,}"
    return f"{val:.2f}"


def check_budget(stats: AssetStats, budget: dict[str, Any]) -> BudgetResult:
    """Evaluate AssetStats against a resolved budget dictionary."""
    violations: list[BudgetViolation] = []

    def check_max(rule: str, label: str, actual: int | float, subject: str | None = None) -> None:
        limit = budget.get(rule)
        if limit is None or actual <= limit:
            return
        prefix = f"{subject}: " if subject else ""
        violations.append(
            BudgetViolation(
                rule=rule,
                actual=actual,
                limit=limit,
                subject=subject,
                message=f"{prefix}{label} {_fmt_num(actual)} exceeds budget {_fmt_num(limit)}",
            )
        )

    check_max("maxTriangles", "triangles", stats.triangles)
    if "maxTrianglesPerMesh" in budget:
        for m in stats.mesh_list:
            subj = f'mesh {m.index} "{m.name}"' if m.name else f"mesh {m.index}"
            check_max("maxTrianglesPerMesh", "triangles", m.triangles, subject=subj)
    check_max("maxVertices", "vertices", stats.vertices)
    check_max("maxDrawCalls", "draw calls", stats.draw_calls)
    check_max("maxMaterials", "materials", stats.materials)
    check_max("maxTextures", "textures", stats.textures)
    check_max("maxNodes", "nodes", stats.nodes)
    check_max("maxJointsPerSkin", "joints in one skin", stats.max_joints_per_skin)
    check_max("maxMorphTargets", "morph targets on one primitive", stats.max_morph_targets)
    check_max("maxAnimations", "animations", stats.animations)
    if "maxFileSizeMB" in budget:
        check_max("maxFileSizeMB", "file size MiB", stats.file_bytes / MIB)
    if "maxTextureMemoryMB" in budget:
        check_max("maxTextureMemoryMB", "estimated texture memory MiB", stats.texture_gpu_bytes / MIB)

    max_tex = budget.get("maxTextureSize")
    require_pot = bool(budget.get("requirePowerOfTwoTextures"))
    for t in stats.texture_list:
        if t.width is None or t.height is None:
            continue
        subj = f'texture {t.index} "{t.name or t.source}"'
        largest = max(t.width, t.height)
        if max_tex is not None and largest > max_tex:
            violations.append(
                BudgetViolation(
                    rule="maxTextureSize",
                    actual=f"{t.width}x{t.height}",
                    limit=max_tex,
                    subject=subj,
                    message=f"{subj}: {t.width}x{t.height} exceeds max texture size {max_tex}",
                )
            )
        if require_pot and t.power_of_two is False:
            violations.append(
                BudgetViolation(
                    rule="requirePowerOfTwoTextures",
                    actual=f"{t.width}x{t.height}",
                    limit=True,
                    subject=subj,
                    message=f"{subj}: {t.width}x{t.height} is not a power of two",
                )
            )

    banned_exts = set(budget.get("disallowExtensions") or [])
    if banned_exts:
        for ext in stats.extensions_used:
            if ext in banned_exts:
                violations.append(
                    BudgetViolation(
                        rule="disallowExtensions",
                        actual=ext,
                        limit=", ".join(sorted(banned_exts)),
                        message=f"extension {ext} is not allowed",
                    )
                )

    return BudgetResult(
        passed=len(violations) == 0,
        violations=violations,
        warnings=list(stats.warnings),
        budget=budget,
        stats=stats,
    )
