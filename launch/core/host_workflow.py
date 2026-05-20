from __future__ import annotations

from functools import partial

from langgraph.graph import END, START, StateGraph

from launch.agent.locate import locate_related_file
from launch.agent.organize.host_restore import restore_host_snapshot
from launch.agent.organize.parselog import generate_log_parser
from launch.agent.organize.rebuild import organize_setup
from launch.agent.organize.save import save_organize_result
from launch.agent.organize.testall import organize_test_cmd
from launch.agent.organize.testone import organize_unit_test
from launch.agent.setup.host_nodes import (
    create_host_snapshot,
    start_host_session,
)
from launch.agent.setup.save import save_setup_result
from launch.agent.setup.setup import setup
from launch.agent.setup.verify import verify
from launch.agent.state import AgentState


def define_host_setup_workflow(max_trials: int = 3, max_steps_setup: int = 20, max_steps_verify: int = 20):
    graph = StateGraph(AgentState)
    graph.add_node("start_host_session", start_host_session)
    graph.add_node("setup", partial(setup, max_steps=max_steps_setup))
    graph.add_node("verify", partial(verify, max_steps=max_steps_verify))
    graph.add_node("snapshot", create_host_snapshot)
    graph.add_node("save_result", save_setup_result)

    graph.add_edge(START, "start_host_session")
    graph.add_edge("start_host_session", "setup")
    graph.add_edge("setup", "verify")
    graph.add_conditional_edges(
        "verify",
        lambda state: (
            "snapshot"
            if state.get("success", False)
            else "save_result"
            if state.get("trials") == max_trials or state.get("exception", False)
            else "setup"
        ),
        {"snapshot": "snapshot", "save_result": "save_result", "setup": "setup"},
    )
    graph.add_edge("snapshot", "save_result")
    graph.add_edge("save_result", END)
    return graph.compile()


def define_host_organize_workflow(max_steps: int = 20):
    graph = StateGraph(AgentState)
    graph.add_node("locate_related_file", locate_related_file)
    graph.add_node("restore_host_snapshot", restore_host_snapshot)
    graph.add_node("rebuild", partial(organize_setup, max_steps=max_steps))
    graph.add_node("testall", partial(organize_test_cmd, max_steps=max_steps))
    graph.add_node("parselog", partial(generate_log_parser, max_steps=max_steps))
    graph.add_node("testone", partial(organize_unit_test, max_steps=max_steps))
    graph.add_node("save_result", save_organize_result)

    graph.add_conditional_edges(
        START,
        lambda state: "restore_host_snapshot" if bool(state.get("docs", "")) else "locate_related_file",
        {"restore_host_snapshot": "restore_host_snapshot", "locate_related_file": "locate_related_file"},
    )
    graph.add_edge("locate_related_file", "restore_host_snapshot")
    graph.add_edge("restore_host_snapshot", "rebuild")
    graph.add_conditional_edges(
        "rebuild",
        lambda state: "return" if (not bool(state.get("success", False))) or bool(state.get("exception", False)) else "continue",
        {"return": "save_result", "continue": "testall"},
    )
    graph.add_conditional_edges(
        "testall",
        lambda state: "return" if (not bool(state.get("success", False))) or bool(state.get("exception", False)) else "continue",
        {"return": "save_result", "continue": "parselog"},
    )
    graph.add_conditional_edges(
        "parselog",
        lambda state: "return" if (not bool(state.get("success", False))) or bool(state.get("exception", False)) else "continue",
        {"return": "save_result", "continue": "testone"},
    )
    graph.add_edge("testone", "save_result")
    graph.add_edge("save_result", END)
    return graph.compile()
