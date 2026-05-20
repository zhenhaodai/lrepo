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
        poetry_packages = self._poetry_dependency_packages(workspace)
        if poetry_packages:
            commands = [
                "uv venv",
                "uv pip install -e .",
                f"uv pip install {' '.join(poetry_packages)}",
            ]
        elif (workspace / "uv.lock").exists():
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
            optional_groups = self._optional_dependency_groups(workspace)
            if optional_groups:
                commands.append(f"uv pip install -e '.[{','.join(optional_groups)}]'")
            commands.append("uv pip install pytest")
        return commands

    def setup_notes(self, workspace: Path) -> list[str]:
        notes: list[str] = []
        poetry_packages = self._poetry_dependency_packages(workspace)
        if poetry_packages:
            notes.append(
                "This project uses legacy [tool.poetry] metadata. In HostRuntime, prefer "
                "`uv venv`, `uv pip install -e .`, then install the listed Poetry "
                f"dependency/dev-dependency packages explicitly: {' '.join(poetry_packages)}."
            )
            notes.append(
                "Avoid `uv sync --dev` for legacy Poetry projects if it does not install "
                "the runtime and dev dependencies; verify imports such as markdown_it and attr."
            )
        optional_groups = self._optional_dependency_groups(workspace)
        if optional_groups:
            notes.append(
                "This project defines PEP 621 optional dependencies. Because its tests may "
                "import preconfigured integrations, install project extras explicitly with "
                f"`uv pip install -e '.[{','.join(optional_groups)}]'` before running all tests."
            )
        return notes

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

    def _poetry_dependency_packages(self, workspace: Path) -> list[str]:
        pyproject = workspace / "pyproject.toml"
        if not pyproject.exists():
            return []

        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except Exception:
            return []

        poetry = data.get("tool", {}).get("poetry", {})
        if not poetry:
            return []

        packages: list[str] = []
        for section_name in ["dependencies", "dev-dependencies"]:
            section = poetry.get(section_name, {})
            if not isinstance(section, dict):
                continue
            for name, spec in section.items():
                if name.lower() == "python":
                    continue
                if isinstance(spec, dict) and spec.get("optional"):
                    continue
                packages.append(name)

        seen: set[str] = set()
        unique_packages: list[str] = []
        for package in packages:
            normalized = package.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            unique_packages.append(package)
        return unique_packages

    def _optional_dependency_groups(self, workspace: Path) -> list[str]:
        pyproject = workspace / "pyproject.toml"
        if not pyproject.exists():
            return []

        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except Exception:
            return []

        groups = data.get("project", {}).get("optional-dependencies", {})
        if not isinstance(groups, dict):
            return []

        preferred = [
            "test",
            "tests",
            "preconf",
            "ujson",
            "orjson",
            "msgpack",
            "pyyaml",
            "tomlkit",
            "tomllib",
            "cbor2",
            "bson",
            "msgspec",
        ]
        selected = [group for group in preferred if group in groups]

        if not selected and (workspace / "tests").exists():
            selected = list(groups.keys())

        seen: set[str] = set()
        unique_groups: list[str] = []
        for group in selected:
            normalized = group.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            unique_groups.append(group)
        return unique_groups
