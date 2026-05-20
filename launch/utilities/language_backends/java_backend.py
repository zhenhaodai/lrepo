from __future__ import annotations

from pathlib import Path
import re

from launch.core.platforms.host_types import RunContext
from launch.utilities.language_backends.base import LanguageBackend


class JavaBackend(LanguageBackend):
    name = "java"
    jdk_bootstrap = (
        "set -e; "
        "if [ ! -x \"$RUN_ROOT/cache/jdk/bin/java\" ]; then "
        "rm -rf \"$RUN_ROOT/cache/jdk\" \"$RUN_ROOT/cache/jdk-extract\"; "
        "mkdir -p \"$RUN_ROOT/cache/jdk-extract\"; "
        "curl -L --fail --retry 3 --connect-timeout 30 --max-time 600 "
        "-o \"$RUN_ROOT/cache/microsoft-jdk21.tar.gz\" "
        "'https://aka.ms/download-jdk/microsoft-jdk-21-macOS-aarch64.tar.gz'; "
        "tar -xzf \"$RUN_ROOT/cache/microsoft-jdk21.tar.gz\" -C \"$RUN_ROOT/cache/jdk-extract\"; "
        "python3 - <<'PY'\n"
        "import os, pathlib\n"
        "root = pathlib.Path(os.environ['RUN_ROOT'])\n"
        "extract_root = root / 'cache' / 'jdk-extract'\n"
        "target = root / 'cache' / 'jdk'\n"
        "homes = list(extract_root.glob('*/Contents/Home')) + list(extract_root.glob('*'))\n"
        "home = next(p for p in homes if (p / 'bin' / 'java').exists())\n"
        "target.symlink_to(home, target_is_directory=True)\n"
        "PY\n"
        "fi"
    )
    maven_bootstrap = (
        "python3 - <<'PY'\n"
        "import os, pathlib, shutil, tarfile, urllib.request\n"
        "root = pathlib.Path(os.environ['RUN_ROOT'])\n"
        "cache = root / 'cache'\n"
        "target = cache / 'maven'\n"
        "if not (target / 'bin' / 'mvn').exists():\n"
        "    url = 'https://archive.apache.org/dist/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz'\n"
        "    tgz = cache / 'apache-maven-3.9.9-bin.tar.gz'\n"
        "    req = urllib.request.Request(url, headers={'User-Agent': 'RepoLaunch-HostRuntime/1.0'})\n"
        "    with urllib.request.urlopen(req) as response, tgz.open('wb') as out:\n"
        "        shutil.copyfileobj(response, out)\n"
        "    extract_root = cache / 'maven-extract'\n"
        "    shutil.rmtree(extract_root, ignore_errors=True)\n"
        "    extract_root.mkdir(parents=True, exist_ok=True)\n"
        "    with tarfile.open(tgz, 'r:gz') as tf:\n"
        "        tf.extractall(extract_root)\n"
        "    extracted = extract_root / 'apache-maven-3.9.9'\n"
        "    if target.exists() or target.is_symlink():\n"
        "        if target.is_symlink() or target.is_file():\n"
        "            target.unlink()\n"
        "        else:\n"
        "            shutil.rmtree(target)\n"
        "    target.symlink_to(extracted, target_is_directory=True)\n"
        "PY"
    )

    def detect(self, workspace: Path) -> bool:
        markers = [
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
            "gradlew",
            "settings.gradle",
            "settings.gradle.kts",
        ]
        return any((workspace / marker).exists() for marker in markers)

    def env(self, ctx: RunContext) -> dict[str, str]:
        return {
            "GRADLE_USER_HOME": str(ctx.cache / "gradle"),
            "MAVEN_OPTS": f"-Dmaven.repo.local={ctx.cache / 'm2'}",
        }

    def setup_commands(self, workspace: Path) -> list[str]:
        module = self._preferred_maven_module(workspace)
        if (workspace / "gradlew").exists():
            return [self.jdk_bootstrap, "chmod +x ./gradlew", "./gradlew testClasses --no-daemon || true"]
        if (workspace / "pom.xml").exists():
            mvn_compile = "mvn -Dmaven.repo.local=$RUN_ROOT/cache/m2 -DskipTests test-compile"
            if module:
                mvn_compile = f"mvn -Dmaven.repo.local=$RUN_ROOT/cache/m2 -pl {module} -am -DskipTests test-compile"
            return [
                self.jdk_bootstrap,
                self.maven_bootstrap,
                mvn_compile,
            ]
        if (workspace / "build.gradle").exists() or (workspace / "build.gradle.kts").exists():
            return [self.jdk_bootstrap, "gradle testClasses --no-daemon || true"]
        return []

    def test_commands(self, workspace: Path) -> list[str]:
        if (workspace / "gradlew").exists():
            return ["./gradlew test --no-daemon"]
        if (workspace / "pom.xml").exists():
            module = self._preferred_maven_module(workspace)
            if module:
                return [f"mvn -Dmaven.repo.local=$RUN_ROOT/cache/m2 -pl {module} -am test"]
            return ["mvn -Dmaven.repo.local=$RUN_ROOT/cache/m2 test"]
        if (workspace / "build.gradle").exists() or (workspace / "build.gradle.kts").exists():
            return ["gradle test --no-daemon"]
        return []

    def _preferred_maven_module(self, workspace: Path) -> str | None:
        pom = workspace / "pom.xml"
        if not pom.exists():
            return None
        try:
            text = pom.read_text()
        except Exception:
            return None
        modules = re.findall(r"<module>([^<]+)</module>", text)
        if not modules:
            return None
        for module in modules:
            name = module.strip()
            if not name or name.startswith("test-") or name in {"metrics", "benchmark", "benchmarks"}:
                continue
            if (workspace / name / "pom.xml").exists():
                return name
        return modules[0].strip()
