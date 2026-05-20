# RepoLaunch HostRuntime Usage

This fork adds an experimental no-image HostRuntime backend for running repository setup and tests directly on the host machine.

It does not pull Docker images, start containers, or commit launch images. The flow is:

```text
host runtime -> isolated run directory -> setup/test commands -> tar snapshot
```

The original Docker/image-based RepoLaunch workflow is still kept as a fallback and reference.

## Supported Languages

The HostRuntime MVP supports:

- Python
- JavaScript
- TypeScript
- Java

Other languages in a dataset can be skipped or left for the original Docker runtime.

## Install RepoLaunch

From the repository root:

```bash
uv sync
```

If `uv` is not installed:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

## Python Package Mirror

HostRuntime injects the JD PyPI mirror into every command:

```bash
UV_DEFAULT_INDEX=https://mirrors.jd.com/pypi/simple
PIP_INDEX_URL=https://mirrors.jd.com/pypi/simple
```

This is equivalent in effect to using:

```toml
[[tool.uv.index]]
url = "https://mirrors.jd.com/pypi/simple"
default = true
```

The mirror is configured at runtime, so tested repositories do not need their `pyproject.toml` files changed.

## Prepare A HostRuntime Dataset

Create a JSONL dataset. For local repositories, use `local_path`:

```jsonl
{"instance_id":"host_py_requests","repo":"psf/requests","base_commit":"cd90742ed94d901759e26766197d0ce7c7bd9c8e","language":"Python","local_path":"/Users/daizhenhao.3/repos/py-requests","problem_statement":"HostRuntime local smoke test."}
{"instance_id":"host_js_chalk","repo":"chalk/chalk","base_commit":"aa06bb5ac3f14df9fda8cfb54274dfc165ddfdef","language":"JavaScript","local_path":"/Users/daizhenhao.3/repos/js-chalk","problem_statement":"HostRuntime local smoke test."}
{"instance_id":"host_ts_type_fest","repo":"sindresorhus/type-fest","base_commit":"9b3659001d664e858aae49ad85059e2d27281eab","language":"TypeScript","local_path":"/Users/daizhenhao.3/repos/ts-type-fest","problem_statement":"HostRuntime local smoke test."}
{"instance_id":"host_java_commons_cli","repo":"apache/commons-cli","base_commit":"17de58009bf9dada031a7b3891014c6de5a089bf","language":"Java","local_path":"/Users/daizhenhao.3/repos/java-commons-cli","problem_statement":"HostRuntime local smoke test."}
```

For GitHub repositories, omit `local_path`; HostRuntime will clone from GitHub using `repo` and `base_commit`.

## Prepare A HostRuntime Config

Example:

```json
{
  "mode": {
    "setup": true,
    "organize": false
  },
  "runtime_backend": "host",
  "host_root": "data/host_more_repos/runs",
  "workspace_root": "data/host_more_repos/workspace",
  "dataset": "data/host_more_repos/dataset.jsonl",
  "print_to_console": true,
  "first_N_repos": -1,
  "overwrite": true,
  "max_workers": 1,
  "cmd_timeout": 15,
  "max_output_bytes": 2000000,
  "model_config": {
    "model": "openai/gpt-4o",
    "temperature": 0
  }
}
```

For HostRuntime setup runs, the original RepoLaunch LLM agent is still used. The agent explores setup commands, runs them in HostRuntime, verifies the test environment, and retries when verification reports an issue. HostRuntime only replaces the Docker/container execution layer.

## Run

Run from the repository root:

```bash
.venv/bin/python -m launch.run --config-path data/host_more_repos/config.json
```

Or, if the environment is activated:

```bash
python -m launch.run --config-path data/host_more_repos/config.json
```

## Output

Each instance gets an isolated directory:

```text
<host_root>/<instance_id>/
  workspace/
  home/
  tmp/
  cache/
    uv/
    npm/
    pnpm/
    yarn/
    m2/
    gradle/
  logs/
    commands.jsonl
  snapshot/
    snapshot.tar.gz
  env.json
```

Successful setup writes:

```text
<workspace_root>/playground/<instance_id>/result.json
<host_root>/<instance_id>/snapshot/snapshot.tar.gz
```

The result records:

```json
{
  "runtime_backend": "host",
  "language_backend": "python|node|java",
  "snapshot_path": ".../snapshot.tar.gz",
  "run_root": ".../runs/<instance_id>",
  "docker_image": null
}
```

## How Runtime Isolation Works

HostRuntime runs commands with a dedicated environment:

```bash
RUN_ROOT=<host_root>/<instance_id>
HOME=$RUN_ROOT/home
TMPDIR=$RUN_ROOT/tmp
UV_CACHE_DIR=$RUN_ROOT/cache/uv
UV_PROJECT_ENVIRONMENT=$RUN_ROOT/workspace/.venv
npm_config_cache=$RUN_ROOT/cache/npm
PNPM_HOME=$RUN_ROOT/cache/pnpm
YARN_CACHE_FOLDER=$RUN_ROOT/cache/yarn
GRADLE_USER_HOME=$RUN_ROOT/cache/gradle
MAVEN_OPTS=-Dmaven.repo.local=$RUN_ROOT/cache/m2
```

The runtime also applies:

- command timeout
- output size cap
- command log recording
- directory snapshot/restore
- basic unsafe command rejection, including `sudo`, `apt install`, `yum install`, `dnf install`, `curl | bash`, `wget | bash`, and dangerous `rm -rf` patterns

This is weak process isolation, not a strong security sandbox.

## Language Behavior

Python backend hints:

- Detects `pyproject.toml`, `uv.lock`, `requirements.txt`, `setup.py`, `tox.ini`, `pytest.ini`, or `tests/`.
- Recommends `uv`.
- Uses JD PyPI mirror through `UV_DEFAULT_INDEX`.
- Recommends `.venv` inside the repository workspace.
- Recommends dependency groups named `test`, `tests`, or `dev` when present.
- Recommends pytest commands when tests are detected.

JavaScript and TypeScript backend hints:

- Detects `package.json`.
- Recommends bootstrapping Node into the instance cache if needed.
- Recommends npm/pnpm/yarn depending on the lockfile.
- Uses per-instance npm/yarn/pnpm cache.
- Recommends `--ignore-scripts` during install to avoid uncontrolled postinstall or native rebuild scripts.
- Recommends `npm test`, plus build/typecheck commands when available.

Java backend hints:

- Detects `pom.xml`, `build.gradle`, `build.gradle.kts`, `gradlew`, or Gradle settings files.
- Recommends bootstrapping JDK/Maven into the instance cache if needed.
- Uses per-instance Maven local repository at `$RUN_ROOT/cache/m2`.
- Uses per-instance Gradle home at `$RUN_ROOT/cache/gradle`.
- Recommends Maven or Gradle test commands with no Docker image.

These backend commands are hints for the LLM agent. The agent still inspects the repository, runs commands, observes failures, adjusts setup, and then verifies the environment.

## What HostRuntime Does Not Promise

HostRuntime does not provide:

- strong sandbox security
- full Docker-equivalent reproducibility
- automatic system package installation
- Docker Compose support
- database, Redis, Kafka, browser E2E, CUDA, or GPU service orchestration
- guaranteed support for native packages requiring system libraries

Use it as a no-image experimental backend for fast local setup/test validation.

## Original RepoLaunch Information

# `🚀 RepoLaunch Agent`

*Turning Any Codebase into Testable Sandbox Environment*

Paper: [RepoLaunch: Automating Build&Test Pipeline of Code Repositories on ANY Language and ANY Platform](https://arxiv.org/abs/2603.05026)

RepoLaunch now supports 
- All mainstram languages : C, C++, C#, Python, Java, Node.js (JS & TS), Go, Rust.
- Building on linux images, android images, windows images.


## Notifications

**[29/Apr/2026]** Add Android platform support. The Android images are built from Linux arch images, which can run on Linux docker and Docker Desktop.

**[28/Mar/2026]**

RepoLaunch now uses LiteLLM to:
  - ensure compatibility with all mainstream LLM providers
  - enable local LLM deployment for agentic training (RFT, RL) based on launch results

RepoLaunch now still uses traditional Thought-Action format for agent actions, because
  - We find that many smaller open-source LMs cannot handle tool call field well.
  - Thought Action in pure text content field ensures best compatibility and feasibility for smaller open-source LMs.

**[01/Mar/2026]** Thanks [GLM-5 Foundation Model](https://arxiv.org/pdf/2602.15763) for using RepoLaunch to create executable environment for agentic RL!

## Launch your Repository

To use RepoLaunch Agent to launch your repository, please refer to [Development.md](./docs/Development.md)

RepoLaunch can:
1) Install all dependencies and build the repository, delivered as a docker image, with docker image layer info collected for Dockerfile reconstruction;
2) Organize the command to rebuild the repository inside a container after repo modifications;
3) Organize command to test the repository, write a parser to parse test output into structured testcase-status mapping, and optionally find per-testcase running command.

The basic workflow of RepoLaunch agent is as follows:

![RepoLaunch Workflow](docs/assets/1.png)

## Contributing

### Contributing to RepoLaunch Source Codes

Please refer to [CONTRIBUTING.md::Contributing to RepoLaunch Source Codes](./CONTRIBUTING.md#contributing-to-repolaunch-source-codes).

### Use RepoLaunch to Create New Software Engineering Benchmarks

So far the major contribution of RepoLaunch is to create tasks for [SWE-bench-Live](https://github.com/microsoft/SWE-bench-Live), where the creation of SWE-tasks is based purely on scraping GitHub issues and PRs. Now SWE-bench-Live datasets have been used for benchmarking of LLMs and coding agents, and training (SFT/RL) of coding LLMs. 

We encourage new research projects to design new kinds of SWE-tasks for LLM benchmarking and training, with task creation automated by RepoLaunch.

![RepoLaunch automated SWE dataset creation](docs/assets/2.png)

### Improve Agentic Repository Build and Management Task based on RepoLaunch

Please refer to [CONTRIBUTING.md::Future Directions to Study](./CONTRIBUTING.md#future-directions-to-study).

## Citations

```bibtex
@article{li2026repolaunch,
  title={RepoLaunch: Automating Build\&Test Pipeline of Code Repositories on ANY Language and ANY Platform},
  author={Li, Kenan and Li, Rongzhi and Zhang, Linghao and Jin, Qirui and Zhu, Liao and Huang, Xiaosong and Zhang, Geng and Zhang, Yikai and He, Shilin and Xie, Chengxing and others},
  journal={arXiv preprint arXiv:2603.05026},
  year={2026}
}
```

## Trademarks

This project may contain trademarks or logos for projects, products, or services. Authorized use of Microsoft
trademarks or logos is subject to and must follow
[Microsoft's Trademark & Brand Guidelines](https://www.microsoft.com/legal/intellectualproperty/trademarks/usage/general).
Use of Microsoft trademarks or logos in modified versions of this project must not cause confusion or imply Microsoft sponsorship.
Any use of third-party trademarks or logos are subject to those third-party's policies.
