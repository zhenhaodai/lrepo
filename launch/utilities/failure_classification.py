from __future__ import annotations


class FailureReason:
    UNSUPPORTED_SYSTEM_PACKAGE = "unsupported_system_package"
    UNSUPPORTED_DOCKER_COMPOSE = "unsupported_docker_compose"
    UNSUPPORTED_EXTERNAL_SERVICE = "unsupported_external_service"
    UNSUPPORTED_BROWSER_E2E = "unsupported_browser_e2e"
    LANGUAGE_VERSION_MISMATCH = "language_version_mismatch"
    DEPENDENCY_INSTALL_FAILED = "dependency_install_failed"
    NATIVE_BUILD_FAILED = "native_build_failed"
    TEST_FAILED = "test_failed"
    TIMEOUT = "timeout"
    OUTPUT_TOO_LARGE = "output_too_large"
    UNSAFE_COMMAND_REJECTED = "unsafe_command_rejected"
    UNKNOWN = "unknown"


def classify_failure(output: str | None) -> str:
    text = (output or "").lower()
    if not text:
        return FailureReason.UNKNOWN
    if "command rejected by hostruntime safety policy" in text:
        return FailureReason.UNSAFE_COMMAND_REJECTED
    if "docker compose" in text or "docker-compose" in text:
        return FailureReason.UNSUPPORTED_DOCKER_COMPOSE
    if "apt-get install" in text or "apt install" in text:
        return FailureReason.UNSUPPORTED_SYSTEM_PACKAGE
    if "connection refused" in text and any(
        service in text for service in ["postgres", "redis", "mysql", "kafka"]
    ):
        return FailureReason.UNSUPPORTED_EXTERNAL_SERVICE
    if "playwright" in text or "cypress" in text:
        return FailureReason.UNSUPPORTED_BROWSER_E2E
    if "node-gyp" in text or "gyp err" in text:
        return FailureReason.NATIVE_BUILD_FAILED
    if "unsupportedclassversionerror" in text or "unsupported class file major version" in text:
        return FailureReason.LANGUAGE_VERSION_MISMATCH
    if "timed out: true" in text or "exit code: 124" in text:
        return FailureReason.TIMEOUT
    if "npm err!" in text or "uv failed" in text or "could not resolve" in text:
        return FailureReason.DEPENDENCY_INSTALL_FAILED
    if "failed" in text or "failure" in text or "error" in text:
        return FailureReason.TEST_FAILED
    return FailureReason.UNKNOWN
