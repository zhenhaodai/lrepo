from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from launch.core.platforms.host_types import RunContext


class LanguageBackend(ABC):
    name: str

    @abstractmethod
    def detect(self, workspace: Path) -> bool:
        raise NotImplementedError

    def env(self, ctx: RunContext) -> dict[str, str]:
        return {}

    @abstractmethod
    def setup_commands(self, workspace: Path) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def test_commands(self, workspace: Path) -> list[str]:
        raise NotImplementedError

    def snapshot_paths(self, ctx: RunContext) -> list[Path]:
        return [ctx.workspace, ctx.home, ctx.cache]
