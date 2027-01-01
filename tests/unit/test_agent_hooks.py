"""Unit tests for Antigravity lifecycle hooks in .agents/hooks/."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
AGENTS_DIR = REPO_ROOT / ".agents"
HOOKS_JSON_PATH = AGENTS_DIR / "hooks.json"
HOOKS_DIR = AGENTS_DIR / "hooks"


def _load_hook_module(module_name: str, filename: str) -> ModuleType:
    hooks_dir_str = str(HOOKS_DIR)
    if hooks_dir_str not in sys.path:
        sys.path.insert(0, hooks_dir_str)
    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(module_name, HOOKS_DIR / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _run_hook_subprocess(script_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    env = dict(os.environ)
    env["CHUNKME_AGENT_METRICS_DISABLED"] = "1"
    proc = subprocess.run(
        [sys.executable, str(HOOKS_DIR / script_name)],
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


@pytest.fixture(autouse=True)
def _disable_metrics_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DISABLED", "1")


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
        "uv pip install bar",
        "uv run pip list",
        "uv run python -m pip install baz",
        "echo ok && pip install x",
        "FOO=1 pip install y",
        "uv add litellm",
        "uv add sentence_transformers>=2.0",
        "uv add deepeval",
        "uv add --group prod deepeval",
        "cat .env",
        "sed -n '1,10p' /app/.env.local",
        "grep KEY .env",
        "rg SECRET .env.prod",
        "cat <.env",
        "grep KEY < .env",
        "cat foo<.env",
        "<.env grep KEY",
        "cat <(cat .env)",
        'echo "$(cat .env)"',
        "echo $(true; git reset --hard)",
        "echo `cat .env.prod`",
        'sh -c "cat .env"',
        'bash -c "git reset --hard"',
        "git push --force origin feat/x",
        "git push -uf origin feat/x",
        "git push --force-with-lease=main origin feat/x",
        "git push origin +feat/x",
        "git -C . push --force origin feat/x",
        "git -c core.autocrlf=false reset --hard",
        "git clean -fdx",
        "git push origin main",
        "git push -u origin HEAD:main",
        "git push origin refs/heads/master",
        'psql "$DATABASE_URL" -c "DROP TABLE chunks;"',
        "python3 -c \"sql = 'DROP DATABASE app'\"",
        "git branch -D feat/unmerged",
        "git branch --delete --force feat/unmerged",
        "git checkout .",
        "git checkout -- .",
        "git checkout HEAD -- .",
        "git checkout ./",
        "git checkout -f main",
        "git restore .",
        "git restore --worktree .",
        "git restore -W .",
    ],
)
def test_pre_command_guard_denies_forbidden_commands(command: str) -> None:
    guard = _load_hook_module("chunkme_pre_command_guard", "pre_command_guard.py")
    result = guard._evaluate(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}}
    )
    assert result["decision"] == "deny"
    assert isinstance(result.get("reason"), str) and result["reason"]


@pytest.mark.parametrize(
    "command",
    [
        "uv add --dev deepeval",
        "uv add --group=dev deepeval",
        "uv add httpx",
        "uv run pytest -v",
        'git commit -m "ban pip and litellm"',
        'grep "litellm" AGENTS.md',
        "echo '$(cat .env)'",
        "uv add --directory frontend foo",
        "cat .env.example",
        "git -C . push -u origin feat/m22-agent-governance-metrics",
        "git reset --soft HEAD~1",
        "git clean -n",
        "git branch -d feat/merged",
        "git checkout main",
        "git checkout -b feat/new main",
        "git restore src/chunk_me/main.py",
        "git restore -s HEAD src/chunk_me/main.py",
    ],
)
def test_pre_command_guard_allows_safe_commands(command: str) -> None:
    guard = _load_hook_module("chunkme_pre_command_guard", "pre_command_guard.py")
    result = guard._evaluate(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}}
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
        ("frontend/src/api/sse.ts", "// eslint-disable-next-line\nconst x = 1;\n", "deny"),
        ("frontend/src/api/sse.ts", "const x = foo as any;\n", "deny"),
        ("frontend/src/api/sse.ts", "// avoid foo as any here\nconst x = 1;\n", "allow"),
        ("frontend/src/api/sse.test.ts", "it.skip('flaky', () => {});\n", "deny"),
        ("frontend/src/api/sse.test.ts", "test.only('focus', () => {});\n", "deny"),
        ("frontend/src/components/Foo.tsx", 'const c = "bg-slate-900";\n', "deny"),
        ("frontend/src/components/Foo.tsx", 'const c = "prose-invert";\n', "deny"),
        (
            "frontend/src/components/Foo.tsx",
            '// avoid bg-slate-900 and prose-invert\nconst c = "bg-[var(--bg-pane)]";\n',
            "allow",
        ),
        (".env", "SECRET=1\n", "deny"),
        ("/tmp/outside/.env", "SECRET=1\n", "deny"),
        (".env.example", "SECRET=\n", "allow"),
        ("pyproject.toml", "[tool.mypy]\nstrict = false\n", "deny"),
        ("pyproject.toml", "ignore_errors = true\n", "deny"),
        ("pyproject.toml", 'module = ["chunk_me.foo"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["litellm>=1.0"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["sentence_transformers>=2.0"]\n', "deny"),
        ("pyproject.toml", 'dependencies = ["httpx>=0.29.0"]\n', "allow"),
        ("pyproject.toml", "# never add 'litellm'\n", "allow"),
    ],
)
def test_pre_edit_guard_enforces_patterns(
    path: str,
    content: str,
    expected_decision: str,
) -> None:
    guard = _load_hook_module("chunkme_pre_edit_guard", "pre_edit_guard.py")
    target = path if path.startswith("/") else str(REPO_ROOT / path)
    result = guard._evaluate(
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": target, "Content": content},
            },
        }
    )
    assert result["decision"] == expected_decision


def test_pre_edit_guard_checks_multi_edits_list() -> None:
    guard = _load_hook_module("chunkme_pre_edit_guard", "pre_edit_guard.py")
    result = guard._evaluate(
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
        }
    )
    assert result["decision"] == "deny"


def test_hook_cli_subprocess_smoke() -> None:
    cmd_res = _run_hook_subprocess(
        "pre_command_guard.py",
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "uv run pytest -q"}}},
    )
    assert cmd_res == {"decision": "allow"}

    edit_res = _run_hook_subprocess(
        "pre_edit_guard.py",
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": str(REPO_ROOT / ".env"), "Content": "A=1\n"},
            },
        },
    )
    assert edit_res["decision"] == "deny"


def test_hook_deny_emits_redacted_metric_event(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metrics_mod = _load_hook_module("_metrics", "_metrics.py")
    monkeypatch.setattr(metrics_mod, "_current_branch", lambda _root: "feat/test")
    metrics_dir = tmp_path / "metrics"
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DISABLED", "0")
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DIR", str(metrics_dir))

    guard = _load_hook_module("chunkme_pre_command_guard", "pre_command_guard.py")
    res = guard._evaluate(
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
        }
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


def test_hook_metrics_fail_open_when_dir_unwritable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metrics_mod = _load_hook_module("_metrics", "_metrics.py")
    monkeypatch.setattr(metrics_mod, "_current_branch", lambda _root: "feat/test")
    blocker_file = tmp_path / "not_a_dir"
    blocker_file.write_text("x", encoding="utf-8")
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DISABLED", "0")
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DIR", str(blocker_file))

    guard = _load_hook_module("chunkme_pre_edit_guard", "pre_edit_guard.py")
    res = guard._evaluate(
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": str(REPO_ROOT / ".env"), "Content": "A=1"},
            },
        }
    )
    assert res["decision"] == "deny"


def test_post_command_metrics_records_gate_outcomes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metrics_mod = _load_hook_module("_metrics", "_metrics.py")
    monkeypatch.setattr(metrics_mod, "_current_branch", lambda _root: "feat/test")
    metrics_dir = tmp_path / "metrics"
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DISABLED", "0")
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DIR", str(metrics_dir))

    post_cmd = _load_hook_module("chunkme_post_command_metrics", "post_command_metrics.py")
    payloads: list[dict[str, Any]] = [
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "uv run pytest -v"}},
            "toolResponse": {
                "output": "test printed exited with code 1\nCommand exited with code 0.\n"
            },
        },
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "uv run mypy ."}},
            "error": "exit status 2",
        },
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "uv run ruff check . && uv run pytest"},
            },
            "error": "exit status 1",
        },
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "cd frontend && npm run build"},
            },
            "toolResponse": {"exitCode": 0},
        },
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "cd frontend && npm run lint:boundaries"},
            },
            "toolResponse": {"exitCode": 0},
        },
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "npm test"}},
            "toolResponse": {"output": "exit status 1\n"},
        },
        {
            "cwd": str(REPO_ROOT),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git status -sb"}},
            "toolResponse": {"exitCode": 0},
        },
    ]
    for payload in payloads:
        post_cmd._record_metrics(payload)

    events = _read_jsonl(metrics_dir / "events.jsonl")
    assert [(e["tool"], e["passed"], e["exit_code"]) for e in events] == [
        ("pytest", True, 0),
        ("mypy", False, 2),
        ("gate_chain", False, 1),
        ("npm_build", True, 0),
        ("npm_boundaries", True, 0),
        ("npm_test", False, 1),
    ]


def test_stop_ruff_check_emits_stop_lint_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metrics_mod = _load_hook_module("_metrics", "_metrics.py")
    monkeypatch.setattr(metrics_mod, "_current_branch", lambda _root: "feat/test")
    metrics_dir = tmp_path / "metrics"
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DISABLED", "0")
    monkeypatch.setenv("CHUNKME_AGENT_METRICS_DIR", str(metrics_dir))

    stop_ruff_check = _load_hook_module("chunkme_stop_ruff_check", "stop_ruff_check.py")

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


def test_post_edit_format_skips_on_error_or_non_python(monkeypatch: pytest.MonkeyPatch) -> None:
    post_fmt = _load_hook_module("chunkme_post_edit_format", "post_edit_format.py")
    calls: list[Any] = []
    monkeypatch.setattr(
        post_fmt.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs))
    )

    post_fmt._run_format(
        {
            "error": "exit status 1",
            "toolCall": {"name": "edit_file", "args": {"Path": "src/chunk_me/main.py"}},
        }
    )
    post_fmt._run_format(
        {
            "toolCall": {"name": "edit_file", "args": {"Path": "README.md"}},
        }
    )
    assert calls == []


@pytest.mark.parametrize(
    "payload",
    [
        {"terminationReason": "USER_CANCELED", "continuationActive": False, "executionNum": 0},
        {"terminationReason": "NO_TOOL_CALL", "continuationActive": True, "executionNum": 0},
        {"terminationReason": "NO_TOOL_CALL", "continuationActive": False, "executionNum": 1},
    ],
)
def test_stop_ruff_check_allows_when_guarded(payload: dict[str, Any]) -> None:
    stop_ruff_check = _load_hook_module("chunkme_stop_ruff_check", "stop_ruff_check.py")
    assert stop_ruff_check._evaluate(payload) == {"decision": "allow"}


def test_common_repo_root_ignores_subdirectory_cwd(tmp_path: Path) -> None:
    common = _load_hook_module("_common", "_common.py")

    assert common.repo_root({"cwd": str(REPO_ROOT / "frontend")}) == REPO_ROOT
    assert common.repo_root({"cwd": str(tmp_path)}) == REPO_ROOT

    (tmp_path / "AGENTS.md").write_text("# test\n", encoding="utf-8")
    assert common.repo_root({"cwd": str(tmp_path)}) == tmp_path.resolve()


_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
_SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def test_all_skills_frontmatter_is_valid_yaml() -> None:
    skills_dir = AGENTS_DIR / "skills"
    skill_files = sorted(skills_dir.glob("*/SKILL.md"))
    assert len(skill_files) >= 10, f"Expected >=10 skills, found {len(skill_files)}"

    for skill_path in skill_files:
        text = skill_path.read_text(encoding="utf-8")
        match = _FRONTMATTER_RE.match(text)
        assert match is not None, f"{skill_path}: missing YAML frontmatter block"
        try:
            data = yaml.safe_load(match.group(1))
        except yaml.YAMLError as exc:
            pytest.fail(f"{skill_path}: invalid YAML frontmatter: {exc}")
        assert isinstance(data, dict), f"{skill_path}: frontmatter must be a mapping"
        name = data.get("name")
        description = data.get("description")
        assert isinstance(name, str) and name.strip(), f"{skill_path}: missing 'name'"
        assert _SKILL_NAME_RE.match(name), f"{skill_path}: invalid skill name '{name}'"
        assert name == skill_path.parent.name, (
            f"{skill_path}: frontmatter name '{name}' != directory '{skill_path.parent.name}'"
        )
        assert isinstance(description, str) and description.strip(), (
            f"{skill_path}: missing 'description'"
        )


def test_agents_md_stays_under_size_budget() -> None:
    assert (REPO_ROOT / "AGENTS.md").stat().st_size < 3000


def test_env_status_collect_runtime_targets_strips_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script_path = AGENTS_DIR / "skills" / "env-status" / "scripts" / "env_status.py"
    spec = importlib.util.spec_from_file_location("chunkme_env_status", script_path)
    assert spec is not None and spec.loader is not None
    env_status = importlib.util.module_from_spec(spec)
    sys.modules["chunkme_env_status"] = env_status
    spec.loader.exec_module(env_status)

    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "APP_ENV=staging",
                "DATABASE_URL=postgresql+asyncpg://user:supersecret@ep-demo.neon.tech:5432/neondb?sslmode=require",
                "REDIS_URL=rediss://default:tok123@upstash.io:6379/0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("SESSION_CLEANUP_INTERVAL_SECONDS", raising=False)

    targets = env_status.collect_runtime_targets(env_file)
    assert targets == {
        "app_env": "staging",
        "database_target": "postgresql+asyncpg://ep-demo.neon.tech:5432/neondb",
        "redis_target": "rediss://upstash.io:6379",
        "session_cleanup_interval_seconds": "default (21600)",
    }
    rendered = json.dumps(targets)
    for leaked in ("user", "supersecret", "tok123", "sslmode"):
        assert leaked not in rendered

    bad_env = tmp_path / ".env.bad"
    bad_env.write_text("DATABASE_URL=postgresql://u:p@host:notaport/db\n", encoding="utf-8")
    assert env_status.collect_runtime_targets(bad_env)["database_target"] == "invalid-url"
