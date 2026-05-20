from __future__ import annotations

import tomllib
from pathlib import Path

from launch.core.platforms.host_types import RunContext
from launch.utilities.language_backends.base import LanguageBackend


class PythonBackend(LanguageBackend):
    name = "python"

    def detect(self, workspace: Path) -> bool:
        markers = [
            "pyproject.toml",
            "uv.lock",
            "requirements.txt",
            "setup.py",
            "setup.cfg",
            "tox.ini",
            "pytest.ini",
        ]
        return any((workspace / marker).exists() for marker in markers)

    def env(self, ctx: RunContext) -> dict[str, str]:
        return {
            "UV_CACHE_DIR": str(ctx.cache / "uv"),
            "UV_PROJECT_ENVIRONMENT": str(ctx.workspace / ".venv"),
        }

    def setup_commands(self, workspace: Path) -> list[str]:
        groups = self._dependency_groups(workspace)
        group_args = " ".join(f"--group {group}" for group in groups)
        commands: list[str]
        if (workspace / "uv.lock").exists():
            suffix = f" {group_args}" if group_args else ""
            commands = [f"uv sync --frozen{suffix}"]
        elif (workspace / "pyproject.toml").exists():
            suffix = f" {group_args}" if group_args else ""
            commands = [f"uv sync{suffix}"]
        elif (workspace / "requirements.txt").exists():
            commands = ["uv venv", "uv pip install -r requirements.txt"]
        elif (workspace / "setup.py").exists():
            commands = ["uv venv", "uv pip install -e ."]
        else:
            commands = ["uv venv"]

        if (workspace / "tests").exists() or (workspace / "pytest.ini").exists():
            commands.append("uv pip install pytest")
        return commands

    def test_commands(self, workspace: Path) -> list[str]:
        if (workspace / "pytest.ini").exists() or (workspace / "tests").exists():
            commands = ["uv run pytest -q"]
            if (workspace / "tox.ini").exists():
                commands.append("uvx tox")
            return commands
        commands = ["uv run pytest -q", "uv run python -m unittest discover"]
        if (workspace / "tox.ini").exists():
            commands.append("uvx tox")
        return commands

    def _dependency_groups(self, workspace: Path) -> list[str]:
        pyproject = workspace / "pyproject.toml"
        if not pyproject.exists():
            return []

        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except Exception:
            return []

        available = data.get("dependency-groups", {})
        preferred = ["test", "tests", "dev"]
        return [group for group in preferred if group in available]
