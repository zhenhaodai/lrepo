from __future__ import annotations

import json
from pathlib import Path

from launch.core.platforms.host_types import RunContext
from launch.utilities.language_backends.base import LanguageBackend


class NodeBackend(LanguageBackend):
    name = "node"
    node_bootstrap = (
        "command -v npm >/dev/null 2>&1 || "
        "python3 - <<'PY'\n"
        "import os, pathlib, platform, shutil, tarfile, urllib.error, urllib.request\n"
        "root = pathlib.Path(os.environ['RUN_ROOT'])\n"
        "cache = root / 'cache'\n"
        "target = cache / 'node'\n"
        "if not (target / 'bin' / 'npm').exists():\n"
        "    machine = platform.machine().lower()\n"
        "    arch = 'arm64' if machine in {'arm64', 'aarch64'} else 'x64'\n"
        "    system = 'darwin' if platform.system().lower() == 'darwin' else 'linux'\n"
        "    versions = ['22.22.2', '22.22.0', '22.21.1', '22.20.0', '22.19.0']\n"
        "    mirrors = ['https://npmmirror.com/mirrors/node', 'https://nodejs.org/dist']\n"
        "    last_error = None\n"
        "    for version in versions:\n"
        "        name = f'node-v{version}-{system}-{arch}'\n"
        "        tgz = cache / f'{name}.tar.gz'\n"
        "        try:\n"
        "            for mirror in mirrors:\n"
        "                url = f'{mirror}/v{version}/{name}.tar.gz'\n"
        "                try:\n"
        "                    req = urllib.request.Request(url, headers={'User-Agent': 'RepoLaunch-HostRuntime/1.0'})\n"
        "                    with urllib.request.urlopen(req, timeout=120) as response, tgz.open('wb') as out:\n"
        "                        shutil.copyfileobj(response, out)\n"
        "                    break\n"
        "                except Exception as exc:\n"
        "                    last_error = exc\n"
        "            else:\n"
        "                raise last_error\n"
        "            extract_root = cache / 'node-extract'\n"
        "            shutil.rmtree(extract_root, ignore_errors=True)\n"
        "            extract_root.mkdir(parents=True, exist_ok=True)\n"
        "            with tarfile.open(tgz, 'r:gz') as tf:\n"
        "                tf.extractall(extract_root)\n"
        "            home = extract_root / name\n"
        "            if target.exists() or target.is_symlink():\n"
        "                if target.is_symlink() or target.is_file():\n"
        "                    target.unlink()\n"
        "                else:\n"
        "                    shutil.rmtree(target)\n"
        "            target.symlink_to(home, target_is_directory=True)\n"
        "            break\n"
        "        except Exception as exc:\n"
        "            last_error = exc\n"
        "    else:\n"
        "        raise RuntimeError(f'Failed to install Node.js: {last_error}')\n"
        "PY"
    )

    def detect(self, workspace: Path) -> bool:
        return (workspace / "package.json").exists()

    def env(self, ctx: RunContext) -> dict[str, str]:
        return {
            "npm_config_cache": str(ctx.cache / "npm"),
            "npm_config_prefix": str(ctx.cache / "npm-global"),
            "PNPM_HOME": str(ctx.cache / "pnpm"),
            "YARN_CACHE_FOLDER": str(ctx.cache / "yarn"),
            "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0",
            "PATH": f"{ctx.cache / 'npm-global' / 'bin'}:{ctx.cache / 'pnpm'}:",
        }

    def setup_commands(self, workspace: Path) -> list[str]:
        bootstrap = [
            self.node_bootstrap,
            (
                "npm config set registry https://registry.npmmirror.com && "
                "npm config set fetch-timeout 120000 && "
                "npm config set fetch-retry-mintimeout 20000 && "
                "npm config set fetch-retry-maxtimeout 120000"
            ),
        ]
        if (workspace / "pnpm-lock.yaml").exists():
            return bootstrap + [
                "npm install -g pnpm --ignore-scripts",
                "pnpm config set registry https://registry.npmmirror.com",
                "pnpm install --frozen-lockfile --ignore-scripts",
            ]
        if (workspace / "yarn.lock").exists():
            return bootstrap + [
                "corepack enable || true",
                "yarn install --frozen-lockfile --ignore-scripts",
            ]
        if (workspace / "package-lock.json").exists():
            return bootstrap + ["npm ci --ignore-scripts"]
        return bootstrap + ["npm install --ignore-scripts"]

    def test_commands(self, workspace: Path) -> list[str]:
        package_json = workspace / "package.json"
        if not package_json.exists():
            return []

        try:
            data = json.loads(package_json.read_text())
        except Exception:
            return ["npm test"]

        scripts = data.get("scripts", {})
        commands: list[str] = []
        if "test" in scripts:
            commands.append("npm test")
        if "build" in scripts:
            commands.append("npm run build")
        if "typecheck" in scripts:
            commands.append("npm run typecheck")
        elif (workspace / "tsconfig.json").exists():
            commands.append("npx tsc --noEmit")
        return commands or ["npm test"]
