"""Read-only, secret-safe system status probe for chunk_me."""

from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import socket
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

KeyState = Literal["SET", "EMPTY", "MISSING"]

EXPECTED_ENV_KEYS: tuple[str, ...] = (
    "APP_ENV",
    "DATABASE_URL",
    "REDIS_URL",
    "DEMO_PASSCODE",
    "ADMIN_PASSCODE",
    "JWT_SECRET_KEY",
    "GEMINI_API_KEY",
    "OPENROUTER_API_KEY",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "GITHUB_TOKEN",
)

LOCAL_PORTS: tuple[tuple[str, int], ...] = (
    ("fastapi", 8000),
    ("container", 8080),
    ("vite", 5173),
    ("postgres", 5432),
    ("redis", 6379),
    ("langfuse", 3000),
)

TOOLCHAIN_BINS: tuple[str, ...] = (
    "uv",
    "python3",
    "node",
    "npm",
    "git",
    "gh",
    "docker",
    "gcloud",
)


@dataclass(frozen=True)
class CommandResult:
    """Result of a read-only subprocess invocation."""

    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class WorktreeInfo:
    """Parsed entry from ``git worktree list --porcelain``."""

    path: str
    head: str
    branch: str


@dataclass(frozen=True)
class PortStatus:
    """TCP reachability status for a local service port."""

    service: str
    port: int
    listening: bool


@dataclass(frozen=True)
class GitStatusSummary:
    """Repository git, branch, worktree, and in-flight feature state."""

    repo_root: str
    branch: str
    head_sha: str
    head_subject: str
    staged: int
    unstaged: int
    untracked: int
    ahead_behind_origin_main: str
    staging_status: str
    worktrees: list[WorktreeInfo]
    in_flight_features: list[str]


@dataclass(frozen=True)
class AlembicStatusSummary:
    """Alembic repository head revisions and live DB migration status."""

    repo_heads: list[str]
    current_status: str
    current_revisions: list[str]


@dataclass(frozen=True)
class ServicesSummary:
    """Local port probes and Docker container status."""

    ports: list[PortStatus]
    docker_status: str
    docker_containers: list[str]


@dataclass(frozen=True)
class ConfigToolchainSummary:
    """Redacted .env key presence, local artifact readiness, and CLI binaries."""

    env_file_present: bool
    env_keys: dict[str, KeyState]
    runtime_targets: dict[str, str]
    artifacts: dict[str, bool]
    tools: dict[str, str | None]


@dataclass(frozen=True)
class GitHubSummary:
    """Optional GitHub PR and workflow run status via ``gh`` CLI."""

    status: str
    open_prs: list[dict[str, object]]
    recent_runs: list[dict[str, object]]


@dataclass(frozen=True)
class SystemStatusReport:
    """Top-level environment status snapshot."""

    generated_at_utc: str
    git: GitStatusSummary
    services: ServicesSummary
    alembic: AlembicStatusSummary
    config_toolchain: ConfigToolchainSummary
    github: GitHubSummary


def run_cmd(args: list[str], cwd: Path, timeout: float = 5.0) -> CommandResult:
    """Execute a read-only command with a hard timeout and safe error capture."""
    try:
        completed = subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return CommandResult(
            returncode=completed.returncode,
            stdout=completed.stdout.strip(),
            stderr=completed.stderr.strip(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return CommandResult(returncode=1, stdout="", stderr=str(exc))


def find_repo_root(start: Path) -> Path:
    """Locate the git top-level directory, falling back to ``start``."""
    res = run_cmd(["git", "rev-parse", "--show-toplevel"], cwd=start)
    if res.returncode == 0 and res.stdout:
        return Path(res.stdout)
    return start


def parse_porcelain_worktrees(output: str) -> list[WorktreeInfo]:
    """Parse ``git worktree list --porcelain`` into structured records."""
    entries: list[WorktreeInfo] = []
    current_path = ""
    current_head = ""
    current_branch = "detached"

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            if current_path:
                entries.append(
                    WorktreeInfo(path=current_path, head=current_head, branch=current_branch)
                )
                current_path = ""
                current_head = ""
                current_branch = "detached"
            continue
        if line.startswith("worktree "):
            current_path = line.removeprefix("worktree ")
        elif line.startswith("HEAD "):
            current_head = line.removeprefix("HEAD ")[:8]
        elif line.startswith("branch "):
            ref = line.removeprefix("branch ")
            current_branch = ref.removeprefix("refs/heads/")

    if current_path:
        entries.append(WorktreeInfo(path=current_path, head=current_head, branch=current_branch))
    return entries


def collect_git_status(repo_root: Path) -> GitStatusSummary:
    """Gather branch, working tree counts, ahead/behind, worktrees, and features."""
    branch_res = run_cmd(["git", "branch", "--show-current"], cwd=repo_root)
    branch = branch_res.stdout or "detached"

    head_res = run_cmd(["git", "log", "-1", "--format=%h%x00%s"], cwd=repo_root)
    if head_res.returncode == 0 and "\x00" in head_res.stdout:
        head_sha, head_subject = head_res.stdout.split("\x00", 1)
    else:
        head_sha, head_subject = "unknown", ""

    status_res = run_cmd(["git", "status", "--porcelain"], cwd=repo_root)
    staged = 0
    unstaged = 0
    untracked = 0
    for line in status_res.stdout.splitlines():
        if len(line) < 2:
            continue
        x_flag, y_flag = line[0], line[1]
        if x_flag == "?" and y_flag == "?":
            untracked += 1
            continue
        if x_flag != " ":
            staged += 1
        if y_flag != " ":
            unstaged += 1

    ab_res = run_cmd(
        ["git", "rev-list", "--left-right", "--count", "origin/main...HEAD"],
        cwd=repo_root,
    )
    if ab_res.returncode == 0 and len(ab_res.stdout.split()) == 2:
        behind, ahead = ab_res.stdout.split()
        ahead_behind = f"+{ahead}/-{behind} vs origin/main"
    else:
        ahead_behind = "origin/main unavailable"

    staging_check = run_cmd(["git", "rev-parse", "--verify", "--quiet", "staging"], cwd=repo_root)
    if staging_check.returncode == 0:
        st_ab = run_cmd(
            ["git", "rev-list", "--left-right", "--count", "staging...HEAD"],
            cwd=repo_root,
        )
        if st_ab.returncode == 0 and len(st_ab.stdout.split()) == 2:
            st_behind, st_ahead = st_ab.stdout.split()
            staging_status = f"exists (+{st_ahead}/-{st_behind} vs staging)"
        else:
            staging_status = "exists"
    else:
        remote_st = run_cmd(
            ["git", "rev-parse", "--verify", "--quiet", "origin/staging"],
            cwd=repo_root,
        )
        staging_status = "origin/staging only" if remote_st.returncode == 0 else "not created"

    wt_res = run_cmd(["git", "worktree", "list", "--porcelain"], cwd=repo_root)
    worktrees = parse_porcelain_worktrees(wt_res.stdout) if wt_res.returncode == 0 else []

    features_dir = repo_root / "docs" / "features"
    in_flight: list[str] = []
    if features_dir.is_dir():
        in_flight = sorted(p.name for p in features_dir.iterdir() if p.is_dir())

    return GitStatusSummary(
        repo_root=str(repo_root),
        branch=branch,
        head_sha=head_sha,
        head_subject=head_subject,
        staged=staged,
        unstaged=unstaged,
        untracked=untracked,
        ahead_behind_origin_main=ahead_behind,
        staging_status=staging_status,
        worktrees=worktrees,
        in_flight_features=in_flight,
    )


def probe_tcp_port(port: int, host: str = "127.0.0.1", timeout: float = 0.25) -> bool:
    """Return True if a local TCP socket accepts connections on ``host:port``."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def collect_services(repo_root: Path) -> ServicesSummary:
    """Probe local service ports and list running Docker containers if available."""
    ports = [
        PortStatus(service=name, port=port, listening=probe_tcp_port(port))
        for name, port in LOCAL_PORTS
    ]

    docker_bin = shutil.which("docker")
    if not docker_bin:
        return ServicesSummary(ports=ports, docker_status="cli not installed", docker_containers=[])

    ps_res = run_cmd(
        [docker_bin, "ps", "--format", "{{.Names}} ({{.Status}})"],
        cwd=repo_root,
        timeout=3.0,
    )
    if ps_res.returncode != 0:
        return ServicesSummary(
            ports=ports,
            docker_status="daemon unreachable",
            docker_containers=[],
        )

    containers = [line for line in ps_res.stdout.splitlines() if line.strip()]
    return ServicesSummary(
        ports=ports,
        docker_status="running",
        docker_containers=containers,
    )


def _extract_string_or_tuple(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.Tuple | ast.List):
        items: list[str] = []
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                items.append(elt.value)
        return items
    return []


def compute_repo_alembic_heads(repo_root: Path) -> list[str]:
    """Compute Alembic head revision IDs statically from ``alembic/versions/*.py``."""
    versions_dir = repo_root / "alembic" / "versions"
    if not versions_dir.is_dir():
        return []

    revisions: set[str] = set()
    referenced_parents: set[str] = set()

    for file_path in sorted(versions_dir.glob("*.py")):
        try:
            tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        except (OSError, SyntaxError):
            continue

        for stmt in tree.body:
            target_name: str | None = None
            value_node: ast.AST | None = None
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                if isinstance(stmt.targets[0], ast.Name):
                    target_name = stmt.targets[0].id
                    value_node = stmt.value
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                target_name = stmt.target.id
                value_node = stmt.value

            if target_name is None or value_node is None:
                continue
            if target_name == "revision":
                revisions.update(_extract_string_or_tuple(value_node))
            elif target_name in {"down_revision", "depends_on"}:
                referenced_parents.update(_extract_string_or_tuple(value_node))

    return sorted(revisions - referenced_parents)


def collect_alembic_status(repo_root: Path, postgres_listening: bool) -> AlembicStatusSummary:
    """Compute repo Alembic heads and optionally check live DB revision."""
    heads = compute_repo_alembic_heads(repo_root)
    if not postgres_listening:
        return AlembicStatusSummary(
            repo_heads=heads,
            current_status="skipped (postgres 127.0.0.1:5432 not listening)",
            current_revisions=[],
        )

    venv_alembic = repo_root / ".venv" / "bin" / "alembic"
    alembic_cmd: list[str]
    if venv_alembic.is_file():
        alembic_cmd = [str(venv_alembic), "current"]
    elif uv_bin := shutil.which("uv"):
        alembic_cmd = [uv_bin, "run", "alembic", "current"]
    elif alembic_bin := shutil.which("alembic"):
        alembic_cmd = [alembic_bin, "current"]
    else:
        return AlembicStatusSummary(
            repo_heads=heads,
            current_status="alembic binary unavailable",
            current_revisions=[],
        )

    res = run_cmd(alembic_cmd, cwd=repo_root, timeout=6.0)
    if res.returncode != 0:
        return AlembicStatusSummary(
            repo_heads=heads,
            current_status="db query failed (check DATABASE_URL credentials)",
            current_revisions=[],
        )

    current_revs: list[str] = []
    for line in res.stdout.splitlines():
        token = line.strip().split(" ", 1)[0]
        if token and not token.startswith("INFO"):
            current_revs.append(token)

    if heads and sorted(current_revs) == sorted(heads):
        status = "up-to-date"
    elif current_revs:
        status = "behind or diverged"
    else:
        status = "uninitialized (no alembic_version)"

    return AlembicStatusSummary(
        repo_heads=heads,
        current_status=status,
        current_revisions=current_revs,
    )


def parse_env_key_states(env_path: Path, keys: tuple[str, ...]) -> tuple[bool, dict[str, KeyState]]:
    """Inspect ``.env`` and process env for key presence WITHOUT reading secret values."""
    file_states: dict[str, KeyState] = {}
    if env_path.is_file():
        try:
            raw_lines = env_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            raw_lines = []
        for raw_line in raw_lines:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line.removeprefix("export ").strip()
            key_part, _, val_part = line.partition("=")
            key_name = key_part.strip()
            cleaned_val = val_part.strip().strip('"').strip("'")
            file_states[key_name] = "SET" if cleaned_val else "EMPTY"

    result: dict[str, KeyState] = {}
    for key in keys:
        if key in file_states:
            result[key] = file_states[key]
        elif key in os.environ:
            result[key] = "SET" if os.environ[key].strip() else "EMPTY"
        else:
            result[key] = "MISSING"

    return env_path.is_file(), result


def _read_env_values(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    try:
        raw_lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for raw_line in raw_lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").strip()
        key_part, _, val_part = line.partition("=")
        key_name = key_part.strip()
        values[key_name] = val_part.strip().strip('"').strip("'")
    return values


def _sanitize_url_target(raw_url: str, *, include_path: bool) -> str:
    if not raw_url:
        return "unset"
    try:
        parts = urlsplit(raw_url)
        port = parts.port
    except ValueError:
        return "invalid-url"
    if not parts.scheme or not parts.hostname:
        return "invalid-url"
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    netloc = f"{host}:{port}" if port is not None else host
    path = parts.path if include_path else ""
    return f"{parts.scheme}://{netloc}{path}"


def collect_runtime_targets(env_path: Path) -> dict[str, str]:
    """Return credential-stripped runtime targets from ``.env`` with env fallback."""
    file_values = _read_env_values(env_path)

    def _get(key: str) -> str:
        if key in file_values:
            return file_values[key].strip()
        return os.environ.get(key, "").strip()

    app_env = _get("APP_ENV") or "unset"
    cleanup_interval = _get("SESSION_CLEANUP_INTERVAL_SECONDS") or "default (21600)"
    return {
        "app_env": app_env,
        "database_target": _sanitize_url_target(_get("DATABASE_URL"), include_path=True),
        "redis_target": _sanitize_url_target(_get("REDIS_URL"), include_path=False),
        "session_cleanup_interval_seconds": cleanup_interval,
    }


def collect_config_toolchain(repo_root: Path) -> ConfigToolchainSummary:
    """Collect redacted .env key states, artifact readiness, and CLI binaries."""
    env_path = repo_root / ".env"
    env_present, env_keys = parse_env_key_states(env_path, EXPECTED_ENV_KEYS)
    runtime_targets = collect_runtime_targets(env_path)

    flashrank_dir = repo_root / ".cache" / "flashrank"
    has_flashrank = flashrank_dir.is_dir() and any(flashrank_dir.iterdir())
    artifacts = {
        ".venv": (repo_root / ".venv").is_dir(),
        "frontend/node_modules": (repo_root / "frontend" / "node_modules").is_dir(),
        "frontend/dist": (repo_root / "frontend" / "dist").is_dir(),
        ".cache/flashrank": has_flashrank,
    }
    tools = {name: shutil.which(name) for name in TOOLCHAIN_BINS}

    return ConfigToolchainSummary(
        env_file_present=env_present,
        env_keys=env_keys,
        runtime_targets=runtime_targets,
        artifacts=artifacts,
        tools=tools,
    )


def collect_github_status(repo_root: Path, skip_remote: bool) -> GitHubSummary:
    """Optionally query open PRs and recent CI runs via ``gh`` CLI."""
    if skip_remote:
        return GitHubSummary(status="skipped (--no-remote)", open_prs=[], recent_runs=[])

    gh_bin = shutil.which("gh")
    if not gh_bin:
        return GitHubSummary(status="gh CLI not installed", open_prs=[], recent_runs=[])

    auth_res = run_cmd([gh_bin, "auth", "status"], cwd=repo_root, timeout=4.0)
    if auth_res.returncode != 0:
        return GitHubSummary(status="gh not authenticated", open_prs=[], recent_runs=[])

    prs: list[dict[str, object]] = []
    pr_res = run_cmd(
        [
            gh_bin,
            "pr",
            "list",
            "--limit",
            "5",
            "--json",
            "number,title,headRefName,state,isDraft,url",
        ],
        cwd=repo_root,
        timeout=6.0,
    )
    if pr_res.returncode == 0 and pr_res.stdout:
        parsed_prs = json.loads(pr_res.stdout)
        if isinstance(parsed_prs, list):
            prs = [item for item in parsed_prs if isinstance(item, dict)]

    runs: list[dict[str, object]] = []
    run_res = run_cmd(
        [
            gh_bin,
            "run",
            "list",
            "--limit",
            "5",
            "--json",
            "databaseId,workflowName,status,conclusion,headBranch,url",
        ],
        cwd=repo_root,
        timeout=6.0,
    )
    if run_res.returncode == 0 and run_res.stdout:
        parsed_runs = json.loads(run_res.stdout)
        if isinstance(parsed_runs, list):
            runs = [item for item in parsed_runs if isinstance(item, dict)]

    return GitHubSummary(status="ok", open_prs=prs, recent_runs=runs)


def render_markdown(report: SystemStatusReport) -> str:
    """Format a concise, human-readable status dashboard."""
    g = report.git
    lines: list[str] = [
        f"# chunk_me System Status ({report.generated_at_utc})",
        "",
        "## 1. Git & Worktrees",
        f"- **Repo Root:** `{g.repo_root}`",
        f"- **Branch:** `{g.branch}` @ `{g.head_sha}` ({g.head_subject})",
        f"- **Working Tree:** staged={g.staged}, unstaged={g.unstaged}, untracked={g.untracked}",
        f"- **Sync:** {g.ahead_behind_origin_main} | **staging:** {g.staging_status}",
        f"- **Worktrees ({len(g.worktrees)}):**",
    ]
    for wt in g.worktrees:
        lines.append(f"  - `{wt.branch}` (`{wt.head}`) -> `{wt.path}`")
    if g.in_flight_features:
        features_str = ", ".join(g.in_flight_features)
        lines.append(f"- **In-Flight Features (`docs/features/`):** {features_str}")
    else:
        lines.append("- **In-Flight Features (`docs/features/`):** none")

    lines.extend(["", "## 2. Local Services & Ports"])
    for p in report.services.ports:
        state = "LISTENING" if p.listening else "closed"
        lines.append(f"- `{p.service}` (`127.0.0.1:{p.port}`): **{state}**")
    lines.append(f"- **Docker:** {report.services.docker_status}")
    for container in report.services.docker_containers:
        lines.append(f"  - {container}")

    a = report.alembic
    lines.extend(
        [
            "",
            "## 3. Database & Alembic Migrations",
            f"- **Repo Heads:** {', '.join(a.repo_heads) if a.repo_heads else 'none'}",
            f"- **Live Status:** {a.current_status}",
        ]
    )
    if a.current_revisions:
        lines.append(f"- **Applied Revisions:** {', '.join(a.current_revisions)}")

    c = report.config_toolchain
    lines.extend(
        [
            "",
            "## 4. Config Keys (Redacted) & Toolchain",
            f"- **`.env` file:** {'present' if c.env_file_present else 'missing'}",
            "- **Env Keys:** " + ", ".join(f"`{k}`={v}" for k, v in c.env_keys.items()),
            "- **Runtime Targets (Sanitized):** "
            + ", ".join(f"`{k}`=`{v}`" for k, v in c.runtime_targets.items()),
            "- **Artifacts:** "
            + ", ".join(f"`{k}`={'ready' if v else 'missing'}" for k, v in c.artifacts.items()),
            "- **Tools:** "
            + ", ".join(f"`{k}`={'ok' if v else 'missing'}" for k, v in c.tools.items()),
        ]
    )

    gh = report.github
    lines.extend(["", f"## 5. GitHub Remote ({gh.status})"])
    if gh.open_prs:
        lines.append("- **Open PRs:**")
        for pr in gh.open_prs:
            lines.append(
                f"  - #{pr.get('number')} `{pr.get('headRefName')}`: "
                f"{pr.get('title')} ({pr.get('state')})"
            )
    if gh.recent_runs:
        lines.append("- **Recent CI Runs:**")
        for run in gh.recent_runs:
            lines.append(
                f"  - {run.get('workflowName')} [`{run.get('headBranch')}`]: "
                f"{run.get('status')} / {run.get('conclusion')}"
            )

    return "\n".join(lines)


def build_report(start_dir: Path, skip_remote: bool) -> SystemStatusReport:
    """Collect all system status sections into a single report object."""
    repo_root = find_repo_root(start_dir)
    git_summary = collect_git_status(repo_root)
    services_summary = collect_services(repo_root)
    pg_listening = any(p.service == "postgres" and p.listening for p in services_summary.ports)
    alembic_summary = collect_alembic_status(repo_root, postgres_listening=pg_listening)
    config_summary = collect_config_toolchain(repo_root)
    github_summary = collect_github_status(repo_root, skip_remote=skip_remote)

    return SystemStatusReport(
        generated_at_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        git=git_summary,
        services=services_summary,
        alembic=alembic_summary,
        config_toolchain=config_summary,
        github=github_summary,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for ``env_status.py``."""
    parser = argparse.ArgumentParser(
        description="Read-only, secret-safe system status snapshot for chunk_me."
    )
    parser.add_argument("--json", action="store_true", help="Output JSON instead of Markdown.")
    parser.add_argument(
        "--no-remote",
        action="store_true",
        help="Skip remote GitHub CLI queries.",
    )
    args = parser.parse_args(argv)

    report = build_report(Path.cwd(), skip_remote=bool(args.no_remote))
    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
