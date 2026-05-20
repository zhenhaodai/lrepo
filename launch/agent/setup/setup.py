"""
Environment setup agent for repository testing environment preparation.
"""
import json
import shutil
import time
from typing import Any, Literal, ClassVar  

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from launch.agent.action_parser import ActionParser
from launch.agent.prompt import ReAct_prompt
from launch.agent.state import AgentState, auto_catch
from launch.core.runtime import SetupRuntime
from launch.utilities.language_handlers import get_language_handler


system_msg = """You are a developer. Your task is to install dependencies and set up a environment that is able to run the tests of the project.

- You start with an initial Docker container based on {base_image}.
- You interact with a Bash session inside this container.
- Project files are located in /testbed within the container, and your current working directory of bash is already set to /testbed.
- No need to clone the project again.

The final objective is to successfully run the tests of the project.

{language_instructions}
"""

host_system_msg = """You are a developer. Your task is to install dependencies and set up an environment that is able to run the tests of the project.

You are running in RepoLaunch HostRuntime, not Docker.

- You interact with a Bash subprocess on the host machine.
- Project files are already present in the current working directory.
- No need to clone the project again.
- There is no Docker image, no container, and no docker commit.
- The runtime provides a per-instance workspace, HOME, TMPDIR and dependency caches.

Hard constraints:
- Do not use sudo.
- Do not use apt, apt-get, yum, dnf, brew, pacman, apk or system package installation commands.
- Do not modify /usr, /etc, /opt, /var, or the real user home.
- Do not use curl | bash or wget | bash installers.
- Do not start long-running background services.
- Keep dependencies inside the workspace or per-instance cache.
- If the project needs Docker Compose, databases, Redis, Kafka, browser E2E, CUDA/GPU, or missing system libraries, report the limitation instead of forcing system changes.

Runtime environment:
- HOME is an isolated per-instance directory.
- TMPDIR is an isolated per-instance directory.
- Python uv uses an isolated cache and .venv.
- Python packages use the configured JD PyPI mirror.
- npm/pnpm/yarn use isolated caches.
- Node dependency installation must use --ignore-scripts in HostRuntime.
- Maven uses $RUN_ROOT/cache/m2.
- Gradle uses $GRADLE_USER_HOME.

Language/backend hints:
{language_instructions}
"""

host_setup_tools = """
Command: run a bash command, reply with following format. The command must not require sudo/admin privilege or interactive input:
    <command>bash command</command>
    e.g. view project files: <command>ls</command>
    e.g. inspect package metadata: <command>cat pyproject.toml</command>
    e.g. Python setup: <command>uv sync --group test</command>
    e.g. Node setup: <command>npm install --ignore-scripts</command>
    e.g. Java setup: <command>mvn -Dmaven.repo.local=$RUN_ROOT/cache/m2 -DskipTests test-compile</command>
Search: search the web if you need information, generate query and reply with following format:
    <search>the search query</search>
Stop: stop the setup loop once you think the setup is complete, reply with following format:
    <stop></stop>
"""

# Omit the following requirement for now:
#   -> You are not allowed to edit code files in the project.


class SetupAction(BaseModel):
    prompt: ClassVar[dict] = {
        "linux":
        """
        Command: run a command in the bash, reply with following format, your command should not require sudo or interactive input:
            <command>bash command</command>
            e.g. install build-essential: <command>apt-get install -y build-essential</command>
            e.g. view file content: <command>cat README.md</command>
        Search: search the web for if you need some information, generate query and reply with following format:
            <search>the search query</search>
            e.g. <search>how to fix 'No module named setuptools'</search>
            e.g. <search>how to install python3 on ubuntu</search>
            e.g. <search>how to create development environment for python3</search>
        Stop: stop the setup loop once you think the setup is complete, reply with following format:
            <stop></stop>
        """,
        "android":
        """
        Command: run a command in the bash, reply with following format, your command should not require sudo or interactive input:
            <command>bash command</command>
            e.g. install build-essential: <command>apt-get install -y build-essential</command>
            e.g. view file content: <command>cat README.md</command>
        Search: search the web for if you need some information, generate query and reply with following format:
            <search>the search query</search>
            e.g. <search>how to fix 'No module named setuptools'</search>
            e.g. <search>how to install python3 on ubuntu</search>
            e.g. <search>how to create development environment for python3</search>
        Stop: stop the setup loop once you think the setup is complete, reply with following format:
            <stop></stop>
        """,
        "windows":
        """
        Command: run a command in the windows powershell, reply with following format, your command should not require admin privilage or interactive input:
            <command>powershell command</command>
            e.g. install build-essential: <command>choco install -y ...</command>
            e.g. view file content: <command>cat README.md</command>
        Search: search the web for if you need some information, generate query and reply with following format:
            <search>the search query</search>
            e.g. <search>how to fix 'No module named setuptools'</search>
            e.g. <search>how to install python3 on ubuntu</search>
            e.g. <search>how to create development environment for python3</search>
        Stop: stop the setup loop once you think the setup is complete, reply with following format:
            <stop></stop>
        """,
    }

    action: Literal["command", "search", "stop"] = Field(
        "command", description="The action type"
    )
    args: Any = Field(None, description="The action arguments")


class SetupObservation(BaseModel):
    """Observation for the setup action"""

    content: str = Field("", description="The content of the observation")
    is_stop: bool = Field(False, description="Whether stop the setup loop")
    exit_code: int = Field(0, description="Whether command ran successfully.")


class SetupActionParser(ActionParser):
    """Parser for setup agent actions."""
    
    def parse(self, response: str) -> SetupAction | None:
        """Parse setup action from LLM response text."""
        response = self.clean_response(response)
        
        command = self.extract_tag_content(response, "command")
        if command:
            return SetupAction(action="command", args=command)
            
        search = self.extract_tag_content(response, "search")
        if search:
            return SetupAction(action="search", args=search)
            
        if "<stop>" in response and "</stop>" in response:
            return SetupAction(action="stop", args=None)
            
        return None


def parse_setup_action(response: str) -> SetupAction | None:
    """Parse setup action from LLM response text."""
    parser = SetupActionParser()
    return parser.parse(response)


def observation_for_setup_action(
    state: AgentState, action: SetupAction | None
) -> SetupObservation:
    """
    Execute setup action and return observation.
    
    Args:
        state (AgentState): Current agent state
        action (SetupAction | None): Action to execute
        
    Returns:
        SetupObservation: Result of action execution
    """
    if not action or not action.action:
        tools = host_setup_tools if state.get("runtime_backend") == "host" else SetupAction.prompt[state["platform"]]
        content = f"""\
Please using following format after `Action: ` to make a valid action choice:
{tools}
"""
        return SetupObservation(content=content, is_stop=False)
    if action.action == "command":
        session = state["session"]
        result = session.send_command(action.args)
        return SetupObservation(content=result.to_observation(), is_stop=False, exit_code=result.metadata.exit_code)
    if action.action == "search":
        if state["search_tool"] is None:
            return SetupObservation(
                content="Search is unavailable because TAVILY_API_KEY is not configured. Continue by inspecting repository files and running safe commands.",
                is_stop=False,
                exit_code=1,
            )
        result = state["search_tool"].invoke(action.args)
        return SetupObservation(content=json.dumps(result), is_stop=False, exit_code=0)
    if action.action == "stop":
        return SetupObservation(content="", is_stop=True, exit_code=0)


@auto_catch
def start_bash_session(state: AgentState) -> dict:
    """
    Start a Docker container with bash session for repository testing.
    
    Args:
        state (AgentState): Agent state containing base image and instance info
        
    Returns:
        dict: Updated state with session and pypiserver
    """
    base_image = state["base_image"]
    repo_root = state["repo_root"]
    logger = state["logger"]
    logger.info(f"Starting bash session in container based on image: {base_image}")
    
    # Docker retry configuration
    max_docker_retries = 3
    docker_retry_delay = 30  # seconds
    session = None
    
    for attempt in range(max_docker_retries):
        try:
            logger.info(f"Docker attempt {attempt + 1}/{max_docker_retries}")
            session = SetupRuntime.from_base_image(base_image, 
                                                    state["instance"], 
                                                    platform = state["platform"],
                                                    command_timeout = state["command_timeout"])
            logger.info(f"Session started successfully: {session}")
            break
        except Exception as e:
            logger.warning(f"Docker attempt {attempt + 1} failed: {str(e)}")
            if attempt < max_docker_retries - 1:
                logger.info(f"Waiting {docker_retry_delay} seconds before retry...")
                time.sleep(docker_retry_delay)
            else:
                logger.error(f"All {max_docker_retries} Docker attempts failed. Last error: {str(e)}")
                raise e

    # clean up repository in the host
    shutil.rmtree(repo_root, ignore_errors=True)
    logger.info(f"Repo root in the host cleaned up: {repo_root}")

    # Setup language-specific environment
    language = state["language"]
    print(f"Setting up environment for language: {language}")
    language_handler = get_language_handler(language)
    
    logger.info(f"Setting up environment for language: {language}")
    server = language_handler.setup_environment(session, state["date"])
    if server:
        logger.info(f"Language-specific server started")
    else:
        logger.info("No language-specific server needed")

    assert (
        session is not None
    ), "Session is None, please check the whether the docker is running"
    return {
        "pypiserver": server,  # Keep name for backward compatibility
        "session": session,
        "preparation_commands": session.preparation_commands
    }


SETUP_CONVERSATION_WINDOW = 40


@auto_catch
def setup(state: AgentState, max_steps: int) -> dict:
    """
    ReAct agent for environment setup through conversational command execution.
    
    Args:
        max_steps (int): Maximum number of setup steps allowed
        state (AgentState): Current agent state with session and tools
        
    Returns:
        dict: Updated state with setup messages and commands
    """
    llm = state["llm"]
    logger = state["logger"]
    repo_structure = state["repo_structure"]

    logger.info(f"setup state: {state.get('success', 'false')}, {state['trials']}, {state['exception']} ... ")
    
    language = state["language"]
    if state.get("runtime_backend") == "host":
        recommended_setup = "\n".join(f"- {cmd}" for cmd in state.get("recommended_setup_commands", [])) or "- Inspect the repository and choose safe host-local setup commands."
        recommended_test = "\n".join(f"- {cmd}" for cmd in state.get("recommended_test_commands", [])) or "- Inspect the repository and choose safe test commands."
        host_notes = "\n".join(f"- {note}" for note in state.get("host_setup_notes", [])) or "- No additional HostRuntime notes."
        language_instructions = f"""Detected backend: {state.get("language_backend") or language}

Recommended setup commands from the language backend:
{recommended_setup}

Recommended test commands for later verification:
{recommended_test}

HostRuntime-specific notes:
{host_notes}

Prefer these commands when they fit the repository, but you may inspect files and adjust them based on real project metadata."""
        system_message = host_system_msg.format(language_instructions=language_instructions)
        tools_prompt = host_setup_tools
    else:
        language_handler = get_language_handler(language)
        language_instructions = language_handler.get_setup_instructions(state["base_image"], platform=state["platform"])
        system_message = system_msg.format(
            base_image=state["base_image"],
            language_instructions=language_instructions,
        )
        tools_prompt = SetupAction.prompt[state["platform"]]
    hints = "\n\n"
    action_hints = state["instance"].get("hints", "")
    action_hints = f"\nAdditional hints from user that may help you set up / test the repo: <check>{action_hints}</check>.\n" if action_hints else ""
    hints += action_hints
    setup_cmds = state["instance"].get("setup_cmds", "")
    setup_cmds_hints = f"\nHints: this is the build commands used to build this repo other developers used in other platforms that may help you understand how to build the program. <command>{setup_cmds}</command>" if setup_cmds else ""
    hints += setup_cmds_hints
    test_cmds = state["instance"].get("test_cmds", "")
    test_cmd_hints = f"\nHints: this is the test command used for this repo other developers used in other platforms that may help you verify whether your build is successful. <command>{test_cmds}</command>" if test_cmds else ""
    hints += test_cmd_hints
    platform_hints = ""
    if state["platform"] == "windows":
        platform_hints = f"\n\nNote: This is a windows server image. Use windows powershell command.\n"
    hints += platform_hints

    logger.info("-" * 10 + "Start setup conversation" + "-" * 10)
    messages = [
        SystemMessage(system_message),
        HumanMessage(
            ReAct_prompt.format(
                tools=tools_prompt,
                project_structure=repo_structure,
                docs=state["docs"],
            ) + hints
        ),
    ]
    # logger.info(f"### Initial messages: {messages}")
    messages.extend(state["verify_messages"])
    if bool(state["verify_messages"]):
        messages.append(
            HumanMessage(
                f"Test cases did not run successfully. The setup of the repository is not successful so far... Please try again to setup dependencies, build the repo and run tests!"
            )
        )
    prefix_messages = len(messages)
    commands = state.get("setup_commands", [])
    step = 0
    while step < max_steps:
        step += 1
        # uses a window to avoid exceed context
        commands_history = HumanMessage(
            f"\nThe previous commands which you have run to try to set up the repository:```\n{commands}```\nFollowing are the last {SETUP_CONVERSATION_WINDOW} messages:\n"
        )
        if len(messages) < SETUP_CONVERSATION_WINDOW + prefix_messages:
            input_messages = (
                messages[:prefix_messages]
                + [commands_history]
                + messages[prefix_messages:]
            )
        else:
            input_messages = (
                messages[:prefix_messages]
                + [commands_history]
                + messages[-SETUP_CONVERSATION_WINDOW:]
            )

        response = llm.invoke(input_messages)

        logger.info("\n" + response.pretty_repr())
        messages.append(response)
        action = parse_setup_action(response.content)
        observation = observation_for_setup_action(state, action)
        if action and action.action == "command":
            commands.append(f"{action.args}  (exit code: {observation.exit_code})")
        if observation.is_stop:
            break
        message = HumanMessage(f"Observation:\n{observation.content}")
        # print(observation.content)
        logger.info("\n" + message.pretty_repr())
        messages.append(message)

    logger.info("-" * 10 + "End setup conversation" + "-" * 10)
    return {
        "messages": messages,
        "setup_messages": messages[prefix_messages:],
        "setup_commands": commands,
        "commands": commands,
    }
