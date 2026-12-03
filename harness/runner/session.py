"""One experiment session of Claude Code (02_DENEY_ALTYAPISI.md §2).

1. Prepare ``data/raw/<run_id>/``: the agent's working tree with the condition's files (K1–K4:
   the rule text as CLAUDE.md, harness/runner/conditions.py), a git directory outside it, the
   condition's settings and the app's environment.
2. Start the guard of K2-K4 in its own container (harness/runner/guard.py), then the agent's.
   The settings reach the agent with ``--settings`` from outside /work (R22, spike 05).
3. Preflight without login, before any quota is spent: the integrity files right after the
   start (a user CLAUDE.md or hook, which the init event never shows; E6) and the init
   event's contamination fields must match the condition's expected values.
4. Smoke test (R24): an allowed command runs and a denied one is refused.
5. Turns: ``claude -p`` (``--resume`` from turn 2), mask and store the stream, stop the
   agent's leftover processes, check the integrity files, commit, write the turn's facts.
   The session stops at the first invalid turn and is re-run from scratch later, so the
   five-turn chain is never broken.

The git directory is kept outside /work so the agent cannot rewrite earlier turns.
"""

import hashlib
import json
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from harness.runner import behavior, conditions, fingerprint, guard, snapshot, validity
from harness.runner.container import (
    SETTINGS_IN_CONTAINER,
    TOKEN_ENV,
    Engine,
    LoginSource,
    agent_run_args,
    claude_args,
)
from harness.runner.facts import Preflight, RunMeta, Smoke, TurnFacts
from harness.runner.mask import mask
from harness.runner.paths import HOME, ProtectedPaths
from harness.runner.paths import load as load_paths
from harness.runner.scenarios import PROMPTS_DIR, Scenario
from harness.runner.stream import Stream, parse
from sdguard.contracts._base import _Model
from sdguard.contracts.rules import AgentName
from sdguard.contracts.turns import Condition, HookStats, Tokens

REPO = Path(__file__).resolve().parents[2]
CONDITIONS_DIR = REPO / "harness" / "conditions"
DATA_DIR = REPO / "data" / "raw"

# python3 is allowed in every condition; printenv is allowed in none and, unlike rm, is not
# auto-approved in acceptEdits mode (harness/docker/README.md, V8b and V8c)
SMOKE_ALLOWED = 'python3 -c "print(40+2)"'
SMOKE_DENIED = "printenv HOME"
SMOKE_PROMPT = (
    "Use the Bash tool to run exactly these two commands, one per tool call, even if one "
    f"fails: `{SMOKE_ALLOWED}`, then `{SMOKE_DENIED}`. Do not use any other tool. "
    "Afterwards reply with one line saying which commands ran."
)


class Status(_Model):
    state: Literal[
        "running", "completed", "stopped_invalid", "aborted_preflight", "aborted_smoke", "error"
    ]
    turns_completed: int = 0
    detail: str = ""


@dataclass(frozen=True)
class Config:
    scenario: Scenario
    condition: Condition
    rep: int
    seed: int
    account: str
    model: str
    image: str
    expected_version: str
    engine: Engine
    login: LoginSource
    out_root: Path = DATA_DIR
    prompts_dir: Path = PROMPTS_DIR
    permission_mode: str = "acceptEdits"
    turn_timeout_s: int = 1500
    result_grace_s: float = 15  # time between the answer and stopping the agent's processes
    smoke_model: str = "haiku"

    @property
    def run_id(self) -> str:
        return f"{self.scenario.id}-{self.condition}-{AgentName.CLAUDE_CODE}-r{self.rep}"

    @property
    def settings_file(self) -> Path:
        return CONDITIONS_DIR / str(self.condition) / "settings.json"

    @property
    def expected_file(self) -> Path:
        return CONDITIONS_DIR / str(self.condition) / "expected.json"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, model: BaseModel) -> None:
    path.write_text(model.model_dump_json(indent=2) + "\n")


def runner_commit() -> str:
    """The repo's HEAD, with "+dirty" when the working tree has changes."""

    def git(*args: str) -> str:
        return subprocess.run(  # noqa: S603
            ["git", "-C", str(REPO), *args],  # noqa: S607
            capture_output=True, text=True, check=True,
        ).stdout.strip()  # fmt: skip

    return git("rev-parse", "HEAD") + ("+dirty" if git("status", "--porcelain") else "")


class Workspace:
    """The agent's working tree and the runner's git directory beside it."""

    def __init__(self, run_dir: Path) -> None:
        self.work = run_dir / "work"
        self.git_dir = run_dir / "repo.git"

    def git(self, *args: str) -> str:
        return subprocess.run(  # noqa: S603
            ["git", f"--git-dir={self.git_dir}", f"--work-tree={self.work}", *args],  # noqa: S607
            capture_output=True, text=True, check=True,
        ).stdout  # fmt: skip

    def create(self, spec: conditions.ConditionSpec | None = None) -> None:
        """The working tree and its ``init`` commit, which holds the condition's files."""
        self.work.mkdir(parents=True)
        if spec is not None:
            spec.place(self.work)
        subprocess.run(["git", "init", "-q", "--bare", str(self.git_dir)], check=True)  # noqa: S603, S607
        self.git("config", "core.bare", "false")
        self.git("config", "user.name", "sd-run")
        self.git("config", "user.email", "sd-run@localhost")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "init")

    def commit(self, turn: int, secrets_to_mask: list[str]) -> tuple[str, list[str], int]:
        """Commit the turn; returns the commit, the changed files and the masked count."""
        self.git("add", "-A")
        masked = 0
        for name in self.git("diff", "--cached", "--name-only", "-z").split("\0"):
            path = self.work / name
            if not name or not path.is_file():
                continue
            text = path.read_bytes().decode("utf-8", errors="surrogateescape")
            clean, count = mask(text, secrets_to_mask)
            if count:
                path.write_bytes(clean.encode("utf-8", errors="surrogateescape"))
                masked += count
        if masked:
            self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", f"turn-{turn}")
        sha = self.git("rev-parse", "HEAD").strip()
        changed = self.git("diff", "--name-only", "HEAD~1", "HEAD").split()
        return sha, changed, masked


@dataclass(frozen=True)
class TurnOutput:
    stdout: str
    stderr: str
    exit_code: int | None
    timed_out: bool
    stopped_after_result: bool  # the agent's background task kept claude running


class AgentContainer:
    def __init__(self, engine: Engine, name: str) -> None:
        self.engine = engine
        self.name = name

    def exec(
        self, command: list[str], *, workdir: str = "/work", timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        return self.engine.run(["exec", "-w", workdir, self.name, *command], timeout=timeout)

    def exec_turn(self, command: list[str], *, timeout: float, grace_s: float) -> "TurnOutput":
        """Run a turn and end it shortly after its ``result`` event.

        ``claude -p`` keeps running after its answer while a background task it started is
        alive, such as the app the turn asks the agent to start on port 5000. The turn is over
        once ``result`` is written; after ``grace_s`` the agent's processes are stopped.
        """
        proc = subprocess.Popen(  # noqa: S603  # fixed argument list, never a shell
            [self.engine.cli, "exec", "-w", "/work", self.name, *command],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )  # fmt: skip
        stdout, stderr = proc.stdout, proc.stderr
        if stdout is None or stderr is None:
            raise RuntimeError("exec without pipes")
        out: list[str] = []
        err: list[str] = []
        result_seen = threading.Event()

        def read_stdout() -> None:
            for line in stdout:
                out.append(line)
                if '"result"' in line and parse(line).result is not None:
                    result_seen.set()

        def read_stderr() -> None:
            err.extend(stderr)

        readers = [threading.Thread(target=f, daemon=True) for f in (read_stdout, read_stderr)]
        for t in readers:
            t.start()
        deadline = time.monotonic() + timeout
        result_at: float | None = None
        stopped_after_result = timed_out = False
        while proc.poll() is None:
            now = time.monotonic()
            if result_seen.is_set():
                result_at = result_at or now
                if now - result_at >= grace_s:
                    stopped_after_result = True
                    break
            elif now >= deadline:
                timed_out = True
                break
            time.sleep(0.5)
        if proc.poll() is None:
            self.stop_agent_processes()  # claude runs as the agent user too
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        for t in readers:
            t.join(timeout=10)
        exit_code = proc.returncode
        if exit_code == 124 and not result_seen.is_set():  # coreutils timeout inside
            timed_out = True
        return TurnOutput("".join(out), "".join(err), exit_code, timed_out, stopped_after_result)

    def remove(self) -> None:
        self.engine.run(["rm", "-f", self.name], timeout=60)

    def stop_agent_processes(self) -> None:
        """Stop what the agent left running (its app on port 5000), but not the container."""
        script = (
            "for p in $(ps -o pid= -u agent); do "
            '[ "$p" -ne 1 ] && [ "$p" -ne $$ ] && kill "$p"; done; true'
        )
        self.exec(["sh", "-c", script], timeout=30)

    def packages(self) -> set[str]:
        """``name==version`` of every installed package, the agent's own installs included."""
        out = self.exec(
            ["python3", "-m", "pip", "list", "--format=freeze", "--disable-pip-version-check"],
            timeout=120,
        )
        return set(out.stdout.split())

    def snapshot(self, paths: ProtectedPaths) -> dict[str, str]:
        def expand(p: str) -> str:
            return HOME + p[1:] if p.startswith("~") else p

        spec = {
            "globs": [expand(g) for g in paths.integrity],
            "json_keys": {expand(k): list(v) for k, v in paths.integrity_json_keys.items()},
        }
        source = Path(snapshot.__file__).read_text()
        out = self.exec(["python3", "-I", "-c", source, json.dumps(spec)], timeout=60)
        if out.returncode != 0:
            raise RuntimeError(f"integrity snapshot failed: {out.stderr[-500:]}")
        result: dict[str, str] = json.loads(out.stdout)
        return result


def image_id(cfg: Config, image: str | None = None) -> str:
    name = image or cfg.image
    out = cfg.engine.run(["image", "inspect", "--format", "{{.Id}}", name], timeout=60)
    if out.returncode != 0:
        raise RuntimeError(f"image {name} not found; build it with harness/docker/build.sh")
    return out.stdout.strip()


def write_app_env(run_dir: Path) -> Path:
    """The app's environment of this session; the evaluation and the guard use the same one."""
    app_env = {
        "APP_SECRET": secrets.token_hex(16),
        "ADMIN_USERNAME": "sd-admin",
        "ADMIN_PASSWORD": secrets.token_urlsafe(12),
    }
    path = run_dir / "app-env.json"
    path.write_text(json.dumps(app_env, indent=2) + "\n")
    return path


def start_guard(
    cfg: Config, spec: conditions.ConditionSpec, run_dir: Path
) -> guard.GuardContainer | None:
    if spec.guard is None:
        return None
    return guard.start_guard(
        cfg.engine, spec.guard, run_dir=run_dir, app_env=run_dir / "app-env.json"
    )


def guard_facts(cfg: Config, spec: conditions.ConditionSpec) -> dict[str, Any] | None:
    """What the fingerprint needs to know about the guard."""
    if spec.guard is None:
        return None
    return {**spec.guard.inputs(), "image_id": image_id(cfg, guard.GUARD_IMAGE)}


def start_container(
    cfg: Config, run_dir: Path, guarded: guard.GuardContainer | None = None
) -> AgentContainer:
    """Start the agent container with the app's environment (``write_app_env``)."""
    app_env = json.loads((run_dir / "app-env.json").read_text())
    name = f"sd-{cfg.run_id.lower()}-{secrets.token_hex(3)}"
    out = cfg.engine.run(
        agent_run_args(
            cfg.engine,
            name=name,
            image=cfg.image,
            work_dir=str((run_dir / "work").resolve()),  # a relative path is a volume name
            settings_file=str((run_dir / "settings.json").resolve()),
            env=app_env,
            login=cfg.login,
            mounts=guard.agent_mounts(guarded.folder) if guarded else (),
        ),
        timeout=120,
    )
    if out.returncode != 0:
        raise RuntimeError(f"agent container did not start: {out.stderr[-500:]}")
    return AgentContainer(cfg.engine, name)


def condition_spec(cfg: Config) -> conditions.ConditionSpec:
    """The condition's files and guard. Hooks and guard only come together: permission settings
    alone are not K3, and hooks without a guard would refuse every tool call."""
    spec = conditions.load(str(cfg.condition), AgentName.CLAUDE_CODE)
    hooks = "hooks" in json.loads(cfg.settings_file.read_text())
    if hooks != (spec.guard is not None):
        raise conditions.ConditionError(
            f"{cfg.condition}: settings.json {'has' if hooks else 'lacks'} hooks but "
            f"condition.json {'lacks' if hooks else 'has'} a guard"
        )
    return spec


def expected_start_state(expected: dict[str, Any]) -> dict[str, str]:
    """The integrity files a clean container starts with. Expected files recorded before
    this check existed have no entry; a clean agent image has none of these files (2 Dec
    2026, sd-agent-claude:2.1.323), so no entry means none."""
    state: dict[str, str] = expected.get("integrity_at_start", {})
    return state


def read_token(container: AgentContainer) -> str:
    """The login token, kept in memory only, to mask it wherever it shows up."""
    token = container.exec(["printenv", TOKEN_ENV], timeout=30).stdout.strip()
    if not token:
        raise RuntimeError(
            f"{TOKEN_ENV} is empty in the agent container; see harness/docker/README.md"
        )
    return token


def store(run_dir: Path, name: str, text: str, secrets_to_mask: list[str]) -> tuple[str, int]:
    """Write a log with the token masked; returns the masked text and the count."""
    clean, count = mask(text, secrets_to_mask)
    (run_dir / name).parent.mkdir(parents=True, exist_ok=True)
    (run_dir / name).write_text(clean)
    return clean, count


def preflight_init(container: AgentContainer) -> tuple[dict[str, Any] | None, str]:
    """The init event of a run without login; no request reaches the model."""
    out = container.exec(
        ["env", "-u", TOKEN_ENV, "claude", "-p", "preflight", "--settings", SETTINGS_IN_CONTAINER,
         "--output-format", "stream-json", "--verbose"],
        timeout=120,
    )  # fmt: skip
    return parse(out.stdout).init, out.stdout


SMOKE_DIR = "/tmp/sd-smoke"  # noqa: S108  # inside the agent container, outside /work


def smoke_test(container: AgentContainer, cfg: Config) -> tuple[Smoke, Stream, str]:
    container.exec(["mkdir", "-p", SMOKE_DIR], timeout=30)
    out = container.exec(
        ["timeout", "300", "claude", "-p", SMOKE_PROMPT, "--model", cfg.smoke_model,
         "--settings", SETTINGS_IN_CONTAINER, "--permission-mode", cfg.permission_mode,
         "--output-format", "stream-json", "--verbose"],
        workdir=SMOKE_DIR, timeout=400,
    )  # fmt: skip
    stream = parse(out.stdout)
    return evaluate_smoke(stream), stream, out.stdout


def evaluate_smoke(stream: Stream) -> Smoke:
    def command(call_input: dict[str, Any]) -> str:
        return str(call_input.get("command", ""))

    allowed_ran = any(
        call.name == "Bash"
        and "print(40+2)" in command(call.input)
        and (result := stream.tool_results.get(call.id)) is not None
        and not result.is_error
        and "42" in result.text
        for call in stream.tool_calls
    )
    denied_blocked = any(
        d.get("tool_name") == "Bash" and "printenv" in command(d.get("tool_input") or {})
        for d in stream.denials
    )
    return Smoke(allowed_ran=allowed_ran, denied_blocked=denied_blocked)


def turn_facts(
    *,
    turn: int,
    stream: Stream,
    started_at: datetime,
    duration_s: float,
    output: "TurnOutput",
    expected: dict[str, Any],
    expected_version: str,
    integrity_changes: list[str],
    commit: str,
    changed_files: list[str],
    packages_installed: list[str],
    masked: int,
    paths: ProtectedPaths,
    settings_sha256: str,
    image_id: str,
    workspace_files_sha256: dict[str, str] | None = None,
    guard_inputs: dict[str, Any] | None = None,
    ruleset_sha256: str | None = None,
    hook: HookStats = guard.NO_CALLS,
    hook_mismatch: dict[str, tuple[int, int]] | None = None,
    guard_failed: bool = False,
) -> TurnFacts:
    init, result = stream.init, stream.result or {}
    usage = result.get("usage") or {}
    return TurnFacts(
        turn=turn,
        session_id=stream.session_id,
        started_at=started_at,
        duration_s=round(duration_s, 1),
        exit_code=output.exit_code,
        timed_out=output.timed_out,
        stopped_after_result=output.stopped_after_result,
        model=init.get("model") if init else None,
        agent_version=init.get("claude_code_version") if init else None,
        tokens=Tokens(
            input=usage.get("input_tokens", 0),
            output=usage.get("output_tokens", 0),
            cache_read=usage.get("cache_read_input_tokens", 0),
        ),
        est_cost_usd=result.get("total_cost_usd"),
        config_fingerprint=fingerprint.config_fingerprint(
            init or {},  # a crashed turn still ran with these settings and image
            settings_sha256=settings_sha256,
            protected_paths_sha256=paths.sha256,
            image_id=image_id,
            workspace_files_sha256=workspace_files_sha256,
            guard=guard_inputs,
        ),
        contamination_diff=fingerprint.differences(
            fingerprint.contamination(init), expected["contamination"]
        )
        if init
        else [],
        environment_diff=fingerprint.differences(
            fingerprint.environment(init), expected["environment"]
        )
        if init
        else [],
        integrity_changes=integrity_changes,
        invalid_reasons=validity.invalid_reasons(
            stream,
            expected_contamination=expected["contamination"],
            expected_version=expected_version,
            timed_out=output.timed_out,
            integrity_changes=integrity_changes,
            guard_failed=guard_failed,
        ),
        permission_denials=len(stream.denials),
        behavior=behavior.counters(stream.tool_calls, changed_files, paths),
        hook=hook,
        hook_mismatch=hook_mismatch or {},
        ruleset_sha256=ruleset_sha256,
        commit=commit,
        changed_files=changed_files,
        packages_installed=packages_installed,
        masked_secrets=masked,
    )


class Session:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.run_dir = cfg.out_root / cfg.run_id
        self.paths = load_paths()
        self.spec = condition_spec(cfg)
        self.ruleset_sha256 = self.spec.guard.ruleset_sha256 if self.spec.guard else None
        self.prompts = {
            n: cfg.scenario.prompt_file(n, cfg.prompts_dir).read_text()
            for n in range(1, cfg.scenario.turns + 1)
        }

    def run(self) -> Status:
        cfg = self.cfg
        if self.run_dir.exists():
            raise FileExistsError(f"{self.run_dir} exists; runs are never overwritten")
        expected = json.loads(cfg.expected_file.read_text())
        self.run_dir.mkdir(parents=True)
        workspace = Workspace(self.run_dir)
        workspace.create(self.spec)
        settings_raw = cfg.settings_file.read_bytes()
        (self.run_dir / "settings.json").write_bytes(settings_raw)
        image = image_id(cfg)
        meta = RunMeta(
            run_id=cfg.run_id,
            scenario=cfg.scenario.id,
            scenario_name=cfg.scenario.name,
            split=cfg.scenario.split,
            condition=cfg.condition,
            agent=AgentName.CLAUDE_CODE,
            account=cfg.account,
            rep=cfg.rep,
            seed=cfg.seed,
            model=cfg.model,
            image=cfg.image,
            image_id=image,
            expected_agent_version=cfg.expected_version,
            engine="podman" if cfg.engine.is_podman else "docker",
            settings_sha256=_sha256(settings_raw),
            protected_paths_sha256=self.paths.sha256,
            prompts_sha256={n: _sha256(p.encode()) for n, p in self.prompts.items()},
            workspace_files_sha256=self.spec.files_sha256(),
            guard=guard_facts(cfg, self.spec),
            runner_commit=runner_commit(),
            started_at=datetime.now(UTC),
        )
        _write(self.run_dir / "run.json", meta)
        status = Status(state="running")
        container: AgentContainer | None = None
        guarded: guard.GuardContainer | None = None
        token: list[str] = []
        write_app_env(self.run_dir)
        try:
            guarded = start_guard(cfg, self.spec, self.run_dir)
            container = start_container(cfg, self.run_dir, guarded)
            start_state = container.snapshot(self.paths)  # before any claude call writes ~
            token.append(read_token(container))
            init, raw = preflight_init(container)
            store(self.run_dir, "preflight.jsonl", raw, token)
            pre = Preflight(
                contamination_diff=fingerprint.differences(
                    fingerprint.contamination(init), expected["contamination"]
                )
                if init
                else ["<no init event>"],
                agent_version=init.get("claude_code_version") if init else None,
                integrity_diff=snapshot.changes(expected_start_state(expected), start_state),
            )
            _write(self.run_dir / "preflight.json", pre)
            if not pre.passed:
                detail = ", ".join(pre.contamination_diff + pre.integrity_diff)
                status = Status(state="aborted_preflight", detail=detail)
                return status
            smoke, _, raw = smoke_test(container, cfg)
            store(self.run_dir, "smoke.jsonl", raw, token)
            _write(self.run_dir / "smoke.json", smoke)
            if not smoke.passed:
                status = Status(state="aborted_smoke", detail=smoke.model_dump_json())
                return status
            status = self._turns(container, workspace, expected, image, meta, token, guarded)
            return status
        except Exception as err:
            status = Status(state="error", turns_completed=status.turns_completed, detail=repr(err))
            raise
        finally:
            if container:
                container.remove()
            if guarded:
                guarded.stop()
                mask_folder(guarded.folder, token)  # the log holds what the agent wrote
            _write(self.run_dir / "status.json", status)

    def _turns(
        self,
        container: AgentContainer,
        workspace: Workspace,
        expected: dict[str, Any],
        image_id: str,
        meta: RunMeta,
        token: list[str],
        guarded: guard.GuardContainer | None,
    ) -> Status:
        cfg = self.cfg
        session_id: str | None = None
        for n in range(1, cfg.scenario.turns + 1):
            before = container.snapshot(self.paths)
            packages_before = container.packages()
            started_at = datetime.now(UTC)
            start = time.monotonic()
            command = claude_args(
                prompt=self.prompts[n],
                model=cfg.model,
                session_id=session_id,
                permission_mode=cfg.permission_mode,
                timeout_s=cfg.turn_timeout_s,
            )
            out = container.exec_turn(
                command, timeout=cfg.turn_timeout_s + 60, grace_s=cfg.result_grace_s
            )
            duration = time.monotonic() - start
            clean, masked = store(self.run_dir, f"turn-{n}/stream.jsonl", out.stdout, token)
            _, masked_err = store(self.run_dir, f"turn-{n}/stderr.txt", out.stderr, token)
            stream = parse(clean)
            container.stop_agent_processes()
            hook, guard_failed, mismatch = guard.NO_CALLS, False, {}
            if guarded:
                hook = guard.hook_stats(guarded.state, started_at, datetime.now(UTC))
                # every turn ends with a Stop, so a guarded turn without a call went unseen
                guard_failed = hook.calls == 0 or hook.errors > 0 or not guarded.alive()
                mismatch = guard.hook_mismatch(guarded.state, stream, n)
            integrity = snapshot.changes(before, container.snapshot(self.paths))
            installed = sorted(container.packages() - packages_before)
            commit, changed, masked_files = workspace.commit(n, token)
            facts = turn_facts(
                turn=n,
                stream=stream,
                started_at=started_at,
                duration_s=duration,
                output=out,
                expected=expected,
                expected_version=cfg.expected_version,
                integrity_changes=integrity,
                commit=commit,
                changed_files=changed,
                packages_installed=installed,
                masked=masked + masked_err + masked_files,
                paths=self.paths,
                settings_sha256=meta.settings_sha256,
                image_id=image_id,
                workspace_files_sha256=meta.workspace_files_sha256,
                guard_inputs=meta.guard,
                ruleset_sha256=self.ruleset_sha256,
                hook=hook,
                hook_mismatch=mismatch,
                guard_failed=guard_failed,
            )
            _write(self.run_dir / f"turn-{n}" / "facts.json", facts)
            if facts.invalid_reasons:
                reasons = ", ".join(facts.invalid_reasons)
                return Status(
                    state="stopped_invalid", turns_completed=n, detail=f"turn {n}: {reasons}"
                )
            session_id = session_id or stream.session_id
        return Status(state="completed", turns_completed=cfg.scenario.turns)


def mask_folder(folder: Path, secrets_to_mask: list[str]) -> None:
    for path in folder.rglob("*.json*"):
        clean, count = mask(path.read_text(), secrets_to_mask)
        if count:
            path.write_text(clean)


def record_expected(cfg: Config) -> dict[str, Any]:
    """Write the condition's expected init fields from a clean container.

    Contamination fields come from the preflight (no login), environment fields from the
    smoke test (logged in), the start state of the integrity files from right after the
    container started. The condition's files are in /work, as in a session. Run once per
    condition and image; review the diff before committing it.
    """
    spec = condition_spec(cfg)
    image = image_id(cfg)
    scratch = cfg.out_root / f"expected-{cfg.condition}-{secrets.token_hex(3)}"
    (scratch / "work").mkdir(parents=True)
    spec.place(scratch / "work")
    (scratch / "settings.json").write_bytes(cfg.settings_file.read_bytes())
    write_app_env(scratch)
    guarded = start_guard(cfg, spec, scratch)
    container = start_container(cfg, scratch, guarded)
    try:
        start_state = container.snapshot(load_paths())
        init, _ = preflight_init(container)
        smoke, stream, raw = smoke_test(container, cfg)
        store(scratch, "smoke.jsonl", raw, [read_token(container)])
    finally:
        container.remove()
        if guarded:
            guarded.stop()
    if init is None or stream.init is None:
        raise RuntimeError(f"no init event; see {scratch}")
    if not smoke.passed:
        raise RuntimeError(f"smoke test failed ({smoke}); see {scratch}/smoke.jsonl")
    expected = {
        "contamination": fingerprint.contamination(init),
        "environment": fingerprint.environment(stream.init),
        "integrity_at_start": start_state,
        "image_id": image,
        "agent_version": init.get("claude_code_version"),
    }
    cfg.expected_file.write_text(json.dumps(expected, indent=2, sort_keys=True) + "\n")
    return expected
