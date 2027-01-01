"""Deterministic AST import-boundary tests for src/chunk_me/ layers."""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src" / "chunk_me"

FORBIDDEN_INTERNAL_EDGES: dict[str, frozenset[str]] = {
    "db": frozenset({"api", "agents", "services", "core", "observability", "bench"}),
    "schemas": frozenset({"api", "agents", "services", "db", "observability", "bench"}),
    "observability": frozenset({"api", "agents", "services", "db", "schemas", "bench"}),
    "core": frozenset({"api", "agents", "services", "observability", "bench"}),
    "services": frozenset({"api", "agents", "bench"}),
    "agents": frozenset({"api", "db", "bench"}),
    "bench": frozenset({"api", "agents", "db"}),
}

FORBIDDEN_EXTERNAL_EDGES: dict[str, frozenset[str]] = {
    "db": frozenset({"fastapi", "starlette", "google", "openai"}),
    "schemas": frozenset({"fastapi", "starlette", "google", "openai"}),
    "services": frozenset({"fastapi", "starlette"}),
    "agents": frozenset({"fastapi", "starlette"}),
    "observability": frozenset({"fastapi", "starlette"}),
    "bench": frozenset({"fastapi", "starlette"}),
    "api": frozenset({"google", "openai"}),
}


def _layer_for_rel_path(rel_path: str) -> str | None:
    parts = Path(rel_path).parts
    if len(parts) < 2:
        return None
    return parts[0]


def _resolve_relative_module(rel_path: str, module: str | None, level: int) -> str | None:
    rel = Path(rel_path)
    base_parts = list(rel.parts[:-1])
    # level=1 means current package; level=2 means parent package.
    ascend = level - 1
    if ascend > len(base_parts):
        return None
    pkg_parts = ["chunk_me", *base_parts[: len(base_parts) - ascend]]
    if module:
        pkg_parts.extend(module.split("."))
    return ".".join(pkg_parts)


def _iter_imported_modules(rel_path: str, tree: ast.AST) -> list[tuple[int, str]]:
    imports: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                resolved = _resolve_relative_module(rel_path, node.module, node.level)
                if resolved is not None:
                    imports.append((node.lineno, resolved))
                    for alias in node.names:
                        if alias.name != "*":
                            imports.append((node.lineno, f"{resolved}.{alias.name}"))
            elif node.module is not None:
                imports.append((node.lineno, node.module))
    return imports


def check_source_imports(rel_path: str, source: str) -> list[str]:
    """Return layer-boundary violation messages for a single module source string."""
    src_layer = _layer_for_rel_path(rel_path)
    if src_layer is None:
        return []

    forbidden_internal = FORBIDDEN_INTERNAL_EDGES.get(src_layer, frozenset())
    forbidden_external = FORBIDDEN_EXTERNAL_EDGES.get(src_layer, frozenset())
    if not forbidden_internal and not forbidden_external:
        return []

    tree = ast.parse(source, filename=rel_path)
    violations: list[str] = []
    seen: set[tuple[int, str]] = set()

    for lineno, mod in _iter_imported_modules(rel_path, tree):
        top = mod.split(".", maxsplit=1)[0]
        if top == "chunk_me":
            parts = mod.split(".")
            if len(parts) >= 2 and parts[1] in forbidden_internal:
                key = (lineno, parts[1])
                if key not in seen:
                    seen.add(key)
                    violations.append(
                        f"{rel_path}:{lineno}: layer '{src_layer}' must not import "
                        f"internal layer '{parts[1]}' (via '{mod}')"
                    )
        elif top in forbidden_external:
            key = (lineno, top)
            if key not in seen:
                seen.add(key)
                violations.append(
                    f"{rel_path}:{lineno}: layer '{src_layer}' must not import "
                    f"external package '{top}' (via '{mod}')"
                )

    return violations


def find_layer_violations(root: Path) -> list[str]:
    """Scan all Python files under root and return all layer-boundary violations."""
    violations: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        rel_path = py_file.relative_to(root).as_posix()
        source = py_file.read_text(encoding="utf-8")
        violations.extend(check_source_imports(rel_path, source))
    return violations


def test_chunk_me_layer_boundaries_have_no_violations() -> None:
    violations = find_layer_violations(SRC_ROOT)
    assert violations == [], "Layer-boundary violations found:\n" + "\n".join(violations)


def test_layer_boundary_checker_proves_rules_bite() -> None:
    assert check_source_imports("services/bad.py", "from fastapi import HTTPException\n")
    assert check_source_imports(
        "db/bad.py", "from chunk_me.services.indexing import run_indexing\n"
    )
    assert check_source_imports("api/v1/bad.py", "import openai\n")
    assert check_source_imports("services/bad.py", "from ..api.v1 import arena\n")
    assert check_source_imports("services/sub/bad.py", "from ...api.v1.arena import router\n")
    assert check_source_imports("schemas/bad.py", "from chunk_me.db.models import Document\n")
    assert check_source_imports("core/bad.py", "from chunk_me.services.llm import base\n")
    # Allowed directions remain clean.
    assert (
        check_source_imports("core/cleanup.py", "from chunk_me.db.models import Document\n") == []
    )
    assert check_source_imports("services/llm/gemini.py", "from google import genai\n") == []
    assert check_source_imports("api/v1/arena.py", "from fastapi import APIRouter\n") == []
