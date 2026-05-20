from __future__ import annotations

from pathlib import Path

from launch.utilities.language_backends.base import LanguageBackend
from launch.utilities.language_backends.java_backend import JavaBackend
from launch.utilities.language_backends.node_backend import NodeBackend
from launch.utilities.language_backends.python_backend import PythonBackend


BACKENDS: list[LanguageBackend] = [
    PythonBackend(),
    NodeBackend(),
    JavaBackend(),
]


def detect_backend(workspace: Path, language_hint: str | None = None) -> LanguageBackend:
    if language_hint:
        hint = language_hint.lower()
        aliases = {
            "javascript": "node",
            "typescript": "node",
            "js": "node",
            "ts": "node",
        }
        wanted = aliases.get(hint, hint)
        for backend in BACKENDS:
            if backend.name == wanted and backend.detect(workspace):
                return backend

    matches = [backend for backend in BACKENDS if backend.detect(workspace)]
    if not matches:
        raise ValueError(f"No supported host language backend detected in {workspace}")

    return matches[0]
