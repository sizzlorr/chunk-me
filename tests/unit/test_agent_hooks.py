"""Unit tests for Antigravity lifecycle hooks in .agents/hooks/."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
AGENTS_DIR = REPO_ROOT / ".agents"
HOOKS_JSON_PATH = AGENTS_DIR / "hooks.json"
HOOKS_DIR = AGENTS_DIR / "hooks"


def _run_hook(
    script_name: str,
    payload: dict[str, Any],
    *,
    env_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    script_path = HOOKS_DIR / script_name
    env = dict(os.environ)
    env["CHUNKME_AGENT_METRICS_DISABLED"] = "1"
    if env_overrides:
        env.update(env_overrides)
    proc = subprocess.run(
        [sys.executable, str(script_path)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=AGENTS_DIR,
        env=env,
        timeout=10,
        check=False,
    )
    assert proc.returncode == 0, f"{script_name} failed: {proc.stderr}"
    data = json.loads(proc.stdout.strip())
    assert isinstance(data, dict)
    return data


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_hooks_json_schema_and_script_paths() -> None:
    config = json.loads(HOOKS_JSON_PATH.read_text(encoding="utf-8"))
    assert isinstance(config, dict)
    assert {
        "chunkme-guardrails",
        "chunkme-auto-format",
        "chunkme-command-metrics",
        "chunkme-stop-lint",
    } <= set(config)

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
        "cat .env",
        "head -n 5 .env.prod",
        "sed -n '1,10p' /app/.env.local",
        "source .env",
        "base64 .env",
        "strings .env.prod",
        "cat <.env",
        "grep KEY < .env",
        "grep KEY<.env",
        "wc -l < .env",
        "wc -l<.env",
        "cat foo<.env",
        "<.env grep KEY",
        "cat <(cat .env)",
        "source <(cat .env)",
        "grep KEY <(cat .env.prod)",
        'echo "$(cat .env)"',
        "echo $(cat .env | head -n 1)",
        "echo $(true; cat .env)",
        "echo $(true; git reset --hard)",
        "echo `cat .env.prod`",
        "echo `cat .env | head -n 1`",
        'sh -c "cat .env"',
        'bash -c "git reset --hard"',
        "git push --force origin feat/x",
        "git push -f",
        "git push -uf origin feat/x",
        "git push --force-with-lease origin feat/x",
        "git push --force-with-lease=main origin feat/x",
        "git push --force-if-includes origin feat/x",
        "git push origin +feat/x",
        "git -C . push --force origin feat/x",
        "git --no-pager push origin main",
        "git -c core.autocrlf=false reset --hard",
        "git reset --hard HEAD~1",
        "git clean -fdx",
        "git push origin main",
        "git push -u origin HEAD:main",
        "git push origin refs/heads/master",
        'psql "$DATABASE_URL" -c "DROP TABLE chunks;"',
        "python3 -c \"sql = 'DROP DATABASE app'\"",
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
        'git commit -m "block git push --force and .env"',
        'grep "litellm" AGENTS.md',
        'grep "pip" AGENTS.md',
        "echo '$(cat .env)'",
        "uv add --directory frontend foo",
        "cat .env.example",
        "head -n 20 .env.prod.example",
        "git -C . push -u origin feat/m22-agent-governance-metrics",
        "git reset --soft HEAD~1",
        "git clean -n",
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
        ("tests/../src/chunk_me/core/sample.py", 'key = os.getenv("API_KEY")\n', "deny"),
        ("src/chunk_me/core/sample.py", "# never use os.environ here\nx = 1\n", "allow"),
        ("src/chunk_me/core/sample.py", "x = 1  # noqa: E501\n", "deny"),
        ("src/chunk_me/core/sample.py", "try:\n    run()\nexcept:\n    pass\n", "deny"),
        ("src/chunk_me/core/sample.py", "try:\n    run()\nexcept Exception:\n    pass\n", "deny"),
        (
            "src/chunk_me/core/sample.py",
            "try:\n    run()\nexcept Exception:  # ignore\n    pass\n",
            "deny",
        ),
        ("src/chunk_me/core/sample.py", "try:\n    run()\nexcept ValueError:\n    pass\n", "allow"),
        ("scripts/demo.py", "x = 1  # noqa\n", "deny"),
        ("tests/unit/test_sample.py", 'key = os.environ["API_KEY"]\n', "allow"),
        ("tests/unit/test_sample.py", "@pytest.mark.skip\ndef test_a(): pass\n", "deny"),
        ("tests/unit/test_sample.py", "@pytest.mark.skipif(True, reason='x')\n", "deny"),
        ("tests/unit/test_agent_hooks.py", "x = 1  # noqa: E501\n@pytest.mark.skip\n", "allow"),
        ("frontend/src/api/sse.ts", "const es = new EventSource('/stream');\n", "deny"),
        ("frontend/src/api/sse.ts", "// avoid new EventSource()\nfetch('/stream');\n", "allow"),
        ("frontend/src/api/sse.ts", "// @ts-ignore\nconst x = 1;\n", "deny"),
        ("frontend/src/api/sse.ts", "// @ts-nocheck\nconst x = 1;\n", "deny"),
        ("frontend/src/api/sse.ts", "// eslint-disable-next-line\nconst x = 1;\n", "deny"),
        ("frontend/src/api/sse.ts", "const x = foo as any;\n", "deny"),
        ("frontend/src/api/sse.ts", "// avoid foo as any here\nconst x = 1;\n", "allow"),
        ("frontend/src/api/sse.test.ts", "it.skip('flaky', () => {});\n", "deny"),
        ("frontend/src/api/sse.test.ts", "test.only('focus', () => {});\n", "deny"),
        (".env", "SECRET=1\n", "deny"),
        (".env.prod", "SECRET=1\n", "deny"),
        ("/tmp/outside/.env", "SECRET=1\n", "deny"),
        (".env.example", "SECRET=\n", "allow"),
        (".env.prod.example", "SECRET=\n", "allow"),
        ("pyproject.toml", "[tool.mypy]\nstrict = false\n", "deny"),
        ("pyproject.toml", "ignore_errors = true\n", "deny"),
        ("pyproject.toml", 'module = ["chunk_me.foo"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["litellm>=1.0"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["torch"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["sentence-transformers"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["sentence_transformers>=2.0"]\n', "deny"),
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
    target = path if path.startswith("/") else str(REPO_ROOT / path)
    result = _run_hook(
        "pre_edit_guard.py",
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": target, "Content": content},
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


def test_hook_deny_emits_redacted_metric_event(tmp_path: Path) -> None:
    metrics_dir = tmp_path / "metrics"
    env_overrides = {
        "CHUNKME_AGENT_METRICS_DISABLED": "0",
        "CHUNKME_AGENT_METRICS_DIR": str(metrics_dir),
    }
    res = _run_hook(
        "pre_command_guard.py",
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "run_command",
                "args": {
                    "CommandLine": (
                        "API_KEY=sk-1234567890abcdef1234 "
                        'psql "postgresql://admin:dbsecret99@db.example/app" '
                        '-c "DROP TABLE chunks;" '
                        "# Bearer eyJhbGciOiJIUzI1NiJ9.secret"
                    )
                },
            },
        },
        env_overrides=env_overrides,
    )
    assert res["decision"] == "deny"

    events = _read_jsonl(metrics_dir / "events.jsonl")
    assert len(events) == 1
    event = events[0]
    assert event["event_type"] == "hook_deny"
    assert event["hook"] == "pre_command_guard"
    assert event["rule_id"] == "destructive_sql"
    assert event["protocol_version"] == "v1-hybrid"
    assert "sk-1234567890abcdef1234" not in event["target"]
    assert "dbsecret99" not in event["target"]
    assert "eyJhbGciOiJIUzI1NiJ9.secret" not in event["target"]
    assert "[REDACTED]" in event["target"]


def test_hook_metrics_fail_open_when_dir_unwritable(tmp_path: Path) -> None:
    blocker_file = tmp_path / "not_a_dir"
    blocker_file.write_text("x", encoding="utf-8")
    res = _run_hook(
        "pre_edit_guard.py",
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": str(REPO_ROOT / ".env"), "Content": "A=1"},
            },
        },
        env_overrides={
            "CHUNKME_AGENT_METRICS_DISABLED": "0",
            "CHUNKME_AGENT_METRICS_DIR": str(blocker_file),
        },
    )
    assert res["decision"] == "deny"


def test_post_command_metrics_records_gate_outcomes(tmp_path: Path) -> None:
    metrics_dir = tmp_path / "metrics"
    env_overrides = {
        "CHUNKME_AGENT_METRICS_DISABLED": "0",
        "CHUNKME_AGENT_METRICS_DIR": str(metrics_dir),
    }

    assert (
        _run_hook(
            "post_command_metrics.py",
            {
                "cwd": str(REPO_ROOT),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "uv run pytest -v"}},
                "toolResponse": {
                    "output": "test printed exited with code 1\nCommand exited with code 0.\n"
                },
            },
            env_overrides=env_overrides,
        )
        == {}
    )
    assert (
        _run_hook(
            "post_command_metrics.py",
            {
                "cwd": str(REPO_ROOT),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "uv run mypy ."}},
                "error": "exit status 2",
            },
            env_overrides=env_overrides,
        )
        == {}
    )
    assert (
        _run_hook(
            "post_command_metrics.py",
            {
                "cwd": str(REPO_ROOT),
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": "uv run ruff check . && uv run pytest"},
                },
                "error": "exit status 1",
            },
            env_overrides=env_overrides,
        )
        == {}
    )
    assert (
        _run_hook(
            "post_command_metrics.py",
            {
                "cwd": str(REPO_ROOT),
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": "cd frontend && npm run build"},
                },
                "toolResponse": {"exitCode": 0},
            },
            env_overrides=env_overrides,
        )
        == {}
    )
    assert (
        _run_hook(
            "post_command_metrics.py",
            {
                "cwd": str(REPO_ROOT),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "npm test"}},
                "toolResponse": {"output": "exit status 1\n"},
            },
            env_overrides=env_overrides,
        )
        == {}
    )
    assert (
        _run_hook(
            "post_command_metrics.py",
            {
                "cwd": str(REPO_ROOT),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "git status -sb"}},
                "toolResponse": {"exitCode": 0},
            },
            env_overrides=env_overrides,
        )
        == {}
    )

    events = _read_jsonl(metrics_dir / "events.jsonl")
    assert [(e["tool"], e["passed"], e["exit_code"]) for e in events] == [
        ("pytest", True, 0),
        ("mypy", False, 2),
        ("gate_chain", False, 1),
        ("npm_build", True, 0),
        ("npm_test", False, 1),
    ]


def test_stop_ruff_check_emits_stop_lint_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metrics_dir = tmp_path / "metrics"
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DISABLED", "0")
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DIR", str(metrics_dir))

    hooks_dir_str = str(HOOKS_DIR)
    if hooks_dir_str not in sys.path:
        sys.path.insert(0, hooks_dir_str)
    spec = importlib.util.spec_from_file_location(
        "stop_ruff_check", HOOKS_DIR / "stop_ruff_check.py"
    )
    assert spec is not None and spec.loader is not None
    stop_ruff_check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stop_ruff_check)

    bad_file = tmp_path / "src" / "bad.py"
    bad_file.parent.mkdir(parents=True)
    bad_file.write_text("import os\n", encoding="utf-8")

    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "add", "src/bad.py"], cwd=tmp_path, check=True, capture_output=True)
    monkeypatch.setattr(stop_ruff_check, "__file__", str(tmp_path / ".agents" / "hooks" / "s.py"))
    ruff_bin = str(REPO_ROOT / ".venv" / "bin" / "ruff")
    monkeypatch.setattr(stop_ruff_check, "_find_ruff", lambda _root: ruff_bin)
    res = stop_ruff_check._evaluate(
        {"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "executionNum": 0}
    )
    assert res["decision"] == "continue"
    events = _read_jsonl(metrics_dir / "events.jsonl")
    assert len(events) == 1
    assert events[0]["event_type"] == "stop_lint_fail"
    assert events[0]["tool"] == "ruff"
    assert events[0]["passed"] is False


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


def test_common_repo_root_ignores_subdirectory_cwd(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("_hook_common", HOOKS_DIR / "_common.py")
    assert spec is not None and spec.loader is not None
    common = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(common)

    assert common.repo_root({"cwd": str(REPO_ROOT / "frontend")}) == REPO_ROOT
    assert common.repo_root({"cwd": str(tmp_path)}) == REPO_ROOT

    (tmp_path / "AGENTS.md").write_text("# test\n", encoding="utf-8")
    assert common.repo_root({"cwd": str(tmp_path)}) == tmp_path.resolve()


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
