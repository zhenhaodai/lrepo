from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tarfile
import time
from pathlib import Path
from typing import Any

from launch.core.platforms.host_types import CommandResult, RunContext


TIMEOUT_EXIT_CODE = 124

FORBIDDEN_PATTERNS = [
    r"\bsudo\b",
    r"\brm\s+-rf\s+/(?:\s|$)",
    r"\brm\s+-rf\s+~",
    r"\bcurl\b.*\|\s*(sh|bash)",
    r"\bwget\b.*\|\s*(sh|bash)",
    r"\bapt(-get)?\s+(install|remove|upgrade|dist-upgrade)\b",
    r"\byum\s+(install|remove|update)\b",
    r"\bdnf\s+(install|remove|update)\b",
    r"\bnpm\s+(install|ci)\b(?![^\n;&]*--ignore-scripts)",
    r"\bpnpm\s+install\b(?![^\n;&]*--ignore-scripts)",
    r"\byarn\s+install\b(?![^\n;&]*--ignore-scripts)",
    r"\bkill\s+-9\s+-1\b",
]


class UnsafeCommandError(RuntimeError):
    pass


class HostRuntime:
    """
    Lightweight non-Docker runtime.

    This is a weak process/host sandbox, not a security boundary. It isolates
    per-instance workspace, HOME, TMPDIR, caches and command logs, then creates
    a directory snapshot instead of committing a Docker image.
    """

    preparation_commands: list[str]

    def __init__(
        self,
        ctx: RunContext,
        command_timeout_sec: int = 1800,
        max_output_bytes: int = 1_000_000,
        extra_env: dict[str, str] | None = None,
    ) -> None:
        self.ctx = ctx
        self.command_timeout_sec = command_timeout_sec
        self.max_output_bytes = max_output_bytes
        self.extra_env = extra_env or {}
        self.command_log_path = self.ctx.logs / "commands.jsonl"
        self.preparation_commands = []
        self.stopped = False

    @classmethod
    def create(
        cls,
        *,
        instance: dict[str, Any],
        host_root: str | Path,
        command_timeout_sec: int = 1800,
        max_output_bytes: int = 1_000_000,
        clean: bool = True,
    ) -> "HostRuntime":
        instance_id = instance["instance_id"].replace("/", "__")
        run_root = Path(host_root).expanduser().resolve() / instance_id
        if clean:
            shutil.rmtree(run_root, ignore_errors=True)

        ctx = RunContext(
            instance_id=instance["instance_id"],
            repo=instance["repo"],
            base_commit=instance["base_commit"],
            run_root=run_root,
            workspace=run_root / "workspace",
            home=run_root / "home",
            tmp=run_root / "tmp",
            cache=run_root / "cache",
            logs=run_root / "logs",
            snapshot_dir=run_root / "snapshot",
        )
        cls._mkdirs(ctx)
        runtime = cls(ctx, command_timeout_sec, max_output_bytes)
        runtime._write_env_manifest()
        return runtime

    @classmethod
    def restore(
        cls,
        *,
        snapshot_path: str | Path,
        restore_root: str | Path,
        command_timeout_sec: int = 1800,
        max_output_bytes: int = 1_000_000,
    ) -> "HostRuntime":
        restore_root = Path(restore_root).expanduser().resolve()
        shutil.rmtree(restore_root, ignore_errors=True)
        restore_root.mkdir(parents=True, exist_ok=True)

        with tarfile.open(snapshot_path, "r:*") as archive:
            archive.extractall(restore_root, filter="data")

        data = json.loads((restore_root / "env.json").read_text())
        ctx = RunContext(
            instance_id=data["instance_id"],
            repo=data["repo"],
            base_commit=data["base_commit"],
            run_root=restore_root,
            workspace=restore_root / "workspace",
            home=restore_root / "home",
            tmp=restore_root / "tmp",
            cache=restore_root / "cache",
            logs=restore_root / "logs",
            snapshot_dir=restore_root / "snapshot",
        )
        cls._mkdirs(ctx)
        return cls(ctx, command_timeout_sec, max_output_bytes)

    @staticmethod
    def _mkdirs(ctx: RunContext) -> None:
        for path in [
            ctx.run_root,
            ctx.workspace,
            ctx.home,
            ctx.tmp,
            ctx.cache,
            ctx.logs,
            ctx.snapshot_dir,
            ctx.run_root / "bin",
            ctx.cache / "uv",
            ctx.cache / "npm",
            ctx.cache / "npm-global",
            ctx.cache / "pnpm",
            ctx.cache / "yarn",
            ctx.cache / "m2",
            ctx.cache / "gradle",
        ]:
            path.mkdir(parents=True, exist_ok=True)

    def clone_repo(self, instance: dict[str, Any]) -> CommandResult:
        if any(self.ctx.workspace.iterdir()):
            return self.run("git status --short", cwd=self.ctx.workspace)

        local_path = instance.get("local_path")
        if local_path:
            source = Path(local_path).expanduser().resolve()
            command = (
                f"git clone --no-hardlinks {sh_quote(source)} {sh_quote(self.ctx.workspace)} && "
                f"cd {sh_quote(self.ctx.workspace)} && "
                f"git reset --hard {sh_quote(self.ctx.base_commit)} && git clean -ffd"
            )
        else:
            repo_url = f"https://github.com/{self.ctx.repo}.git"
            command = (
                f"git clone --no-tags {sh_quote(repo_url)} {sh_quote(self.ctx.workspace)} && "
                f"cd {sh_quote(self.ctx.workspace)} && "
                f"git fetch --depth 1 origin {sh_quote(self.ctx.base_commit)} && "
                f"git reset --hard {sh_quote(self.ctx.base_commit)} && git clean -ffd"
            )
        result = self.run(command, cwd=self.ctx.run_root)
        self.preparation_commands.append(f"clone repository to {self.ctx.workspace} (exit code: {result.exit_code})")
        return result

    def send_command(self, command: str, timeout: int | None = None) -> CommandResult:
        timeout_sec = None if timeout is None else timeout * 60
        return self.run(command, timeout_sec=timeout_sec)

    def run(
        self,
        command: str,
        *,
        cwd: str | Path | None = None,
        timeout_sec: int | None = None,
        allow_unsafe: bool = False,
        extra_env: dict[str, str] | None = None,
    ) -> CommandResult:
        if not allow_unsafe:
            try:
                self._check_command_safety(command)
            except UnsafeCommandError as exc:
                result = CommandResult(
                    command=command,
                    exit_code=126,
                    output=f"[host-runtime safety policy] {exc}\n",
                    cwd=str(Path(cwd or self.ctx.workspace)),
                    timed_out=False,
                )
                self._append_command_log(result)
                return result

        cwd_path = Path(cwd or self.ctx.workspace)
        timeout = timeout_sec or self.command_timeout_sec
        env = os.environ.copy()
        env.update(self.ctx.base_env())
        jdk_home = self.ctx.cache / "jdk"
        if (jdk_home / "bin" / "java").exists():
            env["JAVA_HOME"] = str(jdk_home)
        env["PATH"] = (
            f"{self.ctx.run_root / 'bin'}:"
            f"{self.ctx.cache / 'node' / 'bin'}:"
            f"{self.ctx.cache / 'npm-global' / 'bin'}:"
            f"{jdk_home / 'bin'}:"
            f"{self.ctx.cache / 'nodeenv' / 'bin'}:"
            f"{self.ctx.cache / 'maven' / 'bin'}:"
            f"{os.environ.get('PATH', '')}"
        )
        env.update(self.extra_env)
        if extra_env:
            env.update(extra_env)

        proc = subprocess.Popen(
            command,
            cwd=str(cwd_path),
            shell=True,
            executable="/bin/bash",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            text=True,
            preexec_fn=os.setsid,
        )

        timed_out = False

        try:
            output, _ = proc.communicate(timeout=timeout)
            exit_code = proc.returncode
            total = len(output.encode("utf-8", errors="ignore"))
            if total > self.max_output_bytes:
                keep = self.max_output_bytes // 2
                output = (
                    output[:keep]
                    + f"\n[host-runtime] output truncated at {self.max_output_bytes} bytes\n"
                    + output[-keep:]
                )
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            time.sleep(2)
            if proc.poll() is None:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            output, _ = proc.communicate()
            output += "\n[host-runtime] command timed out\n"
            exit_code = TIMEOUT_EXIT_CODE
        except Exception as exc:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                pass
            output = f"\n[host-runtime exception] {type(exc).__name__}: {exc}\n"
            exit_code = -1

        result = CommandResult(
            command=command,
            exit_code=exit_code,
            output=output,
            cwd=str(cwd_path),
            timed_out=timed_out,
        )
        self._append_command_log(result)
        return result

    def apply_patch(self, patch: str, verbose: bool = False) -> bool:
        patch_file = self.ctx.tmp / "patch.diff"
        patch_file.write_text(patch)
        result = self.run(f"git apply --reject --whitespace=nowarn {sh_quote(patch_file)}")
        if verbose:
            print(result.to_observation(), flush=True)
        return result.exit_code == 0

    def snapshot(self, name: str = "snapshot.tar.gz") -> Path:
        self._write_env_manifest()
        snapshot_path = self.ctx.snapshot_dir / name
        with tarfile.open(snapshot_path, "w:gz") as archive:
            for item in ["workspace", "home", "tmp", "cache", "logs", "env.json"]:
                path = self.ctx.run_root / item
                if path.exists():
                    archive.add(path, arcname=item)
        return snapshot_path

    def commit(self, image_name: str, tag: str = "latest", push: bool = False) -> str:
        return str(self.snapshot())

    def cleanup(self, prune_dangling: bool = True) -> None:
        self.stopped = True

    def _check_command_safety(self, command: str) -> None:
        for pattern in FORBIDDEN_PATTERNS:
            if re.search(pattern, command):
                raise UnsafeCommandError(
                    f"Command rejected by HostRuntime safety policy: {pattern}\n{command}"
                )

    def _append_command_log(self, result: CommandResult) -> None:
        record = {
            "command": result.command,
            "exit_code": result.exit_code,
            "cwd": result.cwd,
            "timed_out": result.timed_out,
            "output_preview": result.output[-4000:],
        }
        with self.command_log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _write_env_manifest(self) -> None:
        manifest = {
            **self.ctx.as_json_dict(),
            "runtime_backend": "host",
            "tools": self._detect_tools(),
        }
        (self.ctx.run_root / "env.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2)
        )

    def _detect_tools(self) -> dict[str, str]:
        tools = {}
        for name, cmd in {
            "python": "python --version",
            "uv": "uv --version",
            "node": "node --version",
            "npm": "npm --version",
            "pnpm": "pnpm --version",
            "yarn": "yarn --version",
            "java": "java -version",
            "mvn": "mvn --version",
            "gradle": "gradle --version",
        }.items():
            try:
                out = subprocess.run(
                    cmd,
                    shell=True,
                    executable="/bin/bash",
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=5,
                ).stdout.strip().splitlines()
                tools[name] = out[0] if out else ""
            except Exception:
                tools[name] = ""
        return tools


def sh_quote(value: str | Path) -> str:
    return "'" + str(value).replace("'", "'\"'\"'") + "'"
