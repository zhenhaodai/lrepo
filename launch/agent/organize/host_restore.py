from __future__ import annotations

from pathlib import Path
from typing import Any

from launch.agent.state import AgentState, auto_catch
from launch.core.platforms.host import HostRuntime


@auto_catch
def restore_host_snapshot(state: AgentState) -> dict[str, Any]:
    snapshot_path = state["instance"].get("snapshot_path") or state.get("snapshot_path")
    if not snapshot_path:
        raise ValueError("Host organize requires snapshot_path from setup result")

    instance_id = state["instance"]["instance_id"].replace("/", "__")
    restore_root = Path(state["host_root"]) / f"{instance_id}__restore"
    runtime = HostRuntime.restore(
        snapshot_path=snapshot_path,
        restore_root=restore_root,
        command_timeout_sec=state["command_timeout"] * 60,
        max_output_bytes=state["max_output_bytes"],
    )
    state["logger"].info(f"Restored host snapshot to {runtime.ctx.run_root}")
    return {
        "session": runtime,
        "runtime_backend": "host",
        "host_context": runtime.ctx.as_json_dict(),
    }
