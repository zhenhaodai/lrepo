from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from launch.core.platforms.base import ANSI_ESCAPE, CmdOutputMetadata


@dataclass
class CommandResult:
    command: str
    exit_code: int
    output: str
    cwd: str
    timed_out: bool = False

    @property
    def metadata(self) -> CmdOutputMetadata:
        return CmdOutputMetadata(
            exit_code=self.exit_code,
            username="host",
            hostname="localhost",
            working_dir=self.cwd,
            py_interpreter_path=None,
        )

    def to_observation(self, strip: bool = True, max_chars: int = 16_000) -> str:
        text = ANSI_ESCAPE.sub("", self.output).replace("\r", "")
        if strip and len(text) > max_chars:
            text = (
                text[: max_chars // 2]
                + "....stripped due to length....\n"
                + text[-max_chars // 2 :]
            )

        return f"""{text}
host@localhost:{self.cwd} $

exit code: {self.exit_code}
timed out: {self.timed_out}
"""


@dataclass
class RunContext:
    instance_id: str
    repo: str
    base_commit: str
    run_root: Path
    workspace: Path
    home: Path
    tmp: Path
    cache: Path
    logs: Path
    snapshot_dir: Path

    def base_env(self) -> dict[str, str]:
        return {
            "RUN_ROOT": str(self.run_root),
            "HOME": str(self.home),
            "TMPDIR": str(self.tmp),
            "UV_CACHE_DIR": str(self.cache / "uv"),
            "UV_PROJECT_ENVIRONMENT": str(self.workspace / ".venv"),
            "UV_DEFAULT_INDEX": "https://mirrors.jd.com/pypi/simple",
            "PIP_INDEX_URL": "https://mirrors.jd.com/pypi/simple",
            "npm_config_cache": str(self.cache / "npm"),
            "npm_config_prefix": str(self.cache / "npm-global"),
            "PNPM_HOME": str(self.cache / "pnpm"),
            "YARN_CACHE_FOLDER": str(self.cache / "yarn"),
            "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0",
            "GRADLE_USER_HOME": str(self.cache / "gradle"),
            "MAVEN_OPTS": f"-Dmaven.repo.local={self.cache / 'm2'}",
        }

    def as_json_dict(self) -> dict:
        data = asdict(self)
        for key, value in data.items():
            if isinstance(value, Path):
                data[key] = str(value)
        return data
