from pathlib import Path

from launch.core.platforms.host import HostRuntime


def make_instance(tmp_path: Path) -> dict:
    source = tmp_path / "source"
    source.mkdir()
    (source / "README.md").write_text("hello")

    import subprocess

    subprocess.run(["git", "init"], cwd=source, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=source, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=source, check=True)
    subprocess.run(["git", "add", "."], cwd=source, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=source, check=True, stdout=subprocess.DEVNULL)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()

    return {
        "instance_id": "host_runtime_test",
        "repo": "local/host-runtime-test",
        "local_path": str(source),
        "base_commit": commit,
    }


def test_host_runtime_rejects_unsafe_command(tmp_path):
    runtime = HostRuntime.create(
        instance={
            "instance_id": "unsafe",
            "repo": "local/unsafe",
            "base_commit": "HEAD",
        },
        host_root=tmp_path / "runs",
    )

    result = runtime.run("sudo apt install -y cmake")
    assert result.exit_code == 126
    assert "host-runtime safety policy" in result.output


def test_host_runtime_snapshot_restore(tmp_path):
    instance = make_instance(tmp_path)
    runtime = HostRuntime.create(instance=instance, host_root=tmp_path / "runs")

    clone_result = runtime.clone_repo(instance)
    assert clone_result.exit_code == 0
    assert (runtime.ctx.workspace / "README.md").read_text() == "hello"

    (runtime.ctx.home / "marker.txt").write_text("home")
    (runtime.ctx.cache / "cache.txt").write_text("cache")
    snapshot = runtime.snapshot()

    restored = HostRuntime.restore(
        snapshot_path=snapshot,
        restore_root=tmp_path / "restored",
    )
    assert (restored.ctx.workspace / "README.md").read_text() == "hello"
    assert (restored.ctx.home / "marker.txt").read_text() == "home"
    assert (restored.ctx.cache / "cache.txt").read_text() == "cache"


def test_host_runtime_timeout(tmp_path):
    runtime = HostRuntime.create(
        instance={
            "instance_id": "timeout",
            "repo": "local/timeout",
            "base_commit": "HEAD",
        },
        host_root=tmp_path / "runs",
        command_timeout_sec=1,
    )

    result = runtime.run("sleep 5")
    assert result.exit_code == 124
    assert result.timed_out is True
