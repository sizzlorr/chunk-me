"""Unit tests for Antigravity lifecycle hooks in .agents/hooks/."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
AGENTS_DIR = REPO_ROOT / ".agents"
HOOKS_JSON_PATH = AGENTS_DIR / "hooks.json"
HOOKS_DIR = AGENTS_DIR / "hooks"


def _run_hook(script_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    script_path = HOOKS_DIR / script_name
    proc = subprocess.run(
        [sys.executable, str(script_path)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=AGENTS_DIR,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 0, f"{script_name} failed: {proc.stderr}"
    data = json.loads(proc.stdout.strip())
    assert isinstance(data, dict)
    return data


def test_hooks_json_schema_and_script_paths() -> None:
    config = json.loads(HOOKS_JSON_PATH.read_text(encoding="utf-8"))
    assert isinstance(config, dict)
    assert {"chunkme-guardrails", "chunkme-auto-format", "chunkme-stop-lint"} <= set(config)

    for hook_name, spec in config.items():
        assert isinstance(spec, dict), hook_name
        for event_name, entries in spec.items():
            assert isinstance(entries, list), f"{hook_name}.{event_name}"
            if event_name in {"PreToolUse", "PostToolUse"}:
                for group in entries:
                    assert "matcher" in group and isinstance(group["matcher"], str)
                    assert isinstance(group["hooks"], list) and group["hooks"]
                    for handler in group["hooks"]:
                        assert handler["type"] == "command"
                        script = handler["command"].split()[1]
                        assert (AGENTS_DIR / script).is_file(), script
            elif event_name == "Stop":
                for handler in entries:
                    assert "matcher" not in handler
                    assert handler["type"] == "command"
                    script = handler["command"].split()[1]
                    assert (AGENTS_DIR / script).is_file(), script


@pytest.mark.parametrize(
    "command",
    [
        "pip install litellm",
        "pip3 install httpx",
        "python -m pip install requests",
        "python3 -m pip install foo",
        "uv pip install bar",
        "uv run pip list",
        "uv run python -m pip install baz",
        "echo ok && pip install x",
        "FOO=1 pip install y",
        "uv add litellm",
        "uv add torch>=2.0",
        "uv add sentence_transformers",
        "uv add cohere",
        "uv add deepeval",
        "uv add --group prod deepeval",
    ],
)
def test_pre_command_guard_denies_forbidden_commands(command: str) -> None:
    result = _run_hook(
        "pre_command_guard.py",
        {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}},
    )
    assert result["decision"] == "deny"
    assert isinstance(result.get("reason"), str) and result["reason"]


@pytest.mark.parametrize(
    "command",
    [
        "uv add --dev deepeval",
        "uv add --group dev deepeval",
        "uv add --group=dev deepeval",
        "uv add httpx",
        "uv run pytest -v",
        'git commit -m "ban pip and litellm"',
        'grep "litellm" AGENTS.md',
        'grep "pip" AGENTS.md',
        "uv add --directory frontend foo",
    ],
)
def test_pre_command_guard_allows_safe_commands(command: str) -> None:
    result = _run_hook(
        "pre_command_guard.py",
        {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}},
    )
    assert result == {"decision": "allow"}


@pytest.mark.parametrize(
    ("path", "content", "expected_decision"),
    [
        ("src/chunk_me/core/sample.py", 'key = os.environ["API_KEY"]\n', "deny"),
        ("src/chunk_me/core/sample.py", 'key = os.getenv("API_KEY")\n', "deny"),
        ("src/chunk_me/core/sample.py", "# never use os.environ here\nx = 1\n", "allow"),
        ("tests/unit/test_sample.py", 'key = os.environ["API_KEY"]\n', "allow"),
        ("frontend/src/api/sse.ts", "const es = new EventSource('/stream');\n", "deny"),
        ("frontend/src/api/sse.ts", "// avoid new EventSource()\nfetch('/stream');\n", "allow"),
        ("pyproject.toml", "[tool.mypy]\nstrict = false\n", "deny"),
        ("pyproject.toml", "ignore_errors = true\n", "deny"),
        ("pyproject.toml", 'module = ["chunk_me.foo"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["litellm>=1.0"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["torch"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["sentence-transformers"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["cohere"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["httpx>=0.29.0"]\n', "allow"),
        ("pyproject.toml", "# never add 'litellm'\n", "allow"),
    ],
)
def test_pre_edit_guard_enforces_patterns(
    path: str,
    content: str,
    expected_decision: str,
) -> None:
    result = _run_hook(
        "pre_edit_guard.py",
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": str(REPO_ROOT / path), "Content": content},
            },
        },
    )
    assert result["decision"] == expected_decision


def test_pre_edit_guard_checks_multi_edits_list() -> None:
    result = _run_hook(
        "pre_edit_guard.py",
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "edit_file",
                "args": {
                    "Path": "src/chunk_me/main.py",
                    "Edits": [
                        {"Target": "a", "Replacement": "b"},
                        {"Target": "c", "Replacement": 'os.environ.get("X")'},
                    ],
                },
            },
        },
    )
    assert result["decision"] == "deny"


def test_post_edit_format_skips_on_error_or_non_python() -> None:
    assert (
        _run_hook(
            "post_edit_format.py",
            {
                "error": "exit status 1",
                "toolCall": {"name": "edit_file", "args": {"Path": "src/chunk_me/main.py"}},
            },
        )
        == {}
    )
    assert (
        _run_hook(
            "post_edit_format.py",
            {
                "toolCall": {"name": "edit_file", "args": {"Path": "README.md"}},
            },
        )
        == {}
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"terminationReason": "USER_CANCELED", "continuationActive": False, "executionNum": 0},
        {"terminationReason": "NO_TOOL_CALL", "continuationActive": True, "executionNum": 0},
        {"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "executionNum": 1},
    ],
)
def test_stop_ruff_check_allows_when_guarded(payload: dict[str, Any]) -> None:
    assert _run_hook("stop_ruff_check.py", payload) == {"decision": "allow"}


def test_scoped_rules_frontmatter_and_agents_md_budget() -> None:
    rules_dir = AGENTS_DIR / "rules"
    expected_rules = ("frontend.md", "backend-db-infra.md", "ai-rag-security.md")
    for name in expected_rules:
        rule_path = rules_dir / name
        assert rule_path.is_file(), f"Missing scoped rule: {rule_path}"
        text = rule_path.read_text(encoding="utf-8")
        assert text.startswith("---\n"), name
        parts = text.split("---\n", maxsplit=2)
        assert len(parts) == 3, f"Unclosed YAML frontmatter in {name}"
        frontmatter = parts[1]
        assert "trigger: glob" in frontmatter, name
        assert "globs:" in frontmatter, name
        assert "description:" in frontmatter, name

    agents_md_bytes = len((REPO_ROOT / "AGENTS.md").read_bytes())
    assert agents_md_bytes < 3000, f"AGENTS.md grew to {agents_md_bytes} bytes"
