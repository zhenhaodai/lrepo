from __future__ import annotations

from typing import Any

from launch.agent.state import AgentState, auto_catch
from launch.core.platforms.host import HostRuntime
from launch.utilities.language_backends.registry import detect_backend


@auto_catch
def start_host_session(state: AgentState) -> dict[str, Any]:
    instance = state["instance"]
    logger = state["logger"]

    runtime = HostRuntime.create(
        instance=instance,
        host_root=state["host_root"],
        command_timeout_sec=state["command_timeout"] * 60,
        max_output_bytes=state["max_output_bytes"],
    )

    logger.info(f"Starting host session in {runtime.ctx.run_root}")
    clone_result = runtime.clone_repo(instance)
    if clone_result.exit_code != 0:
        return {
            "session": runtime,
            "success": False,
            "exception": RuntimeError(clone_result.to_observation()),
        }

    backend = detect_backend(runtime.ctx.workspace, language_hint=state["language"])
    logger.info(f"Detected host language backend: {backend.name}")

    setup_commands = backend.setup_commands(runtime.ctx.workspace)
    test_commands = backend.test_commands(runtime.ctx.workspace)
    setup_notes = []
    if hasattr(backend, "setup_notes"):
        setup_notes = backend.setup_notes(runtime.ctx.workspace)

    return {
        "session": runtime,
        "pypiserver": None,
        "base_image": "host-runtime-no-image",
        "runtime_backend": "host",
        "language_backend": backend.name,
        "host_context": runtime.ctx.as_json_dict(),
        "recommended_setup_commands": setup_commands,
        "recommended_test_commands": test_commands,
        "host_setup_notes": setup_notes,
        "preparation_commands": runtime.preparation_commands,
    }


@auto_catch
def run_recommended_setup(state: AgentState) -> dict[str, Any]:
    runtime: HostRuntime = state["session"]
    logger = state["logger"]
    commands: list[str] = []
    observations: list[str] = []

    for command in state.get("recommended_setup_commands", []):
        logger.info(f"[host setup] {command}")
        result = runtime.run(command)
        commands.append(f"{command}  (exit code: {result.exit_code})")
        observations.append(result.to_observation())
        if result.exit_code != 0:
            return {
                "setup_commands": commands,
                "commands": commands,
                "success": False,
                "issue": result.to_observation(),
            }

    return {
        "setup_commands": commands,
        "commands": commands,
        "success": True,
        "setup_observation": "\n\n".join(observations),
    }


@auto_catch
def run_recommended_tests(state: AgentState) -> dict[str, Any]:
    runtime: HostRuntime = state["session"]
    logger = state["logger"]
    commands: list[str] = []
    observations: list[str] = []

    for command in state.get("recommended_test_commands", []):
        logger.info(f"[host verify] {command}")
        result = runtime.run(command)
        commands.append(command)
        observations.append(result.to_observation())
        if result.exit_code == 0:
            return {
                "test_commands": commands,
                "commands": commands,
                "success": True,
                "test_output": result.output,
                "verify_messages": [],
            }

    return {
        "test_commands": commands,
        "commands": commands,
        "success": False,
        "issue": "\n\n".join(observations),
        "test_output": observations[-1] if observations else "",
        "verify_messages": [],
    }


@auto_catch
def create_host_snapshot(state: AgentState) -> dict[str, Any]:
    runtime: HostRuntime = state["session"]
    snapshot_path = runtime.snapshot()
    state["logger"].info(f"Host snapshot created: {snapshot_path}")
    return {
        "snapshot_path": str(snapshot_path),
        "docker_image": None,
        "runtime_backend": "host",
    }
