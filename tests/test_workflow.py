from __future__ import annotations

from helpers import ROOT

WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
SETUP_ACTION = ROOT / ".github" / "actions" / "setup-podman" / "action.yml"


def workflow_text() -> str:
    return WORKFLOW.read_text()


def test_release_workflow_exists() -> None:
    assert WORKFLOW.is_file(), WORKFLOW


def test_release_workflow_triggers_on_tags_only() -> None:
    text = workflow_text()
    assert "tags:" in text, text
    assert '"v*"' in text or "'v*'" in text, text
    assert "pull_request" not in text, text
    assert "branches:" not in text, text


def test_release_workflow_uses_both_native_runners() -> None:
    text = workflow_text()
    assert "ubuntu-24.04-arm" in text, text
    assert "linux/arm64" in text, text
    assert "linux/amd64" in text, text
    assert "register-qemu" not in text, text
    assert "docker/setup-qemu-action" not in text, text


def test_release_workflow_uploads_every_artifact_format() -> None:
    text = workflow_text()
    for pattern in ("out/*.deb", "out/*.rpm", "out/*.pkg.tar.zst", "out/*-user.tar.gz"):
        assert pattern in text, f"{pattern} missing from workflow"


def test_release_workflow_builds_combined_checksums_and_publishes() -> None:
    text = workflow_text()
    assert "make print-release-assets" in text, text
    assert "sha256sum" in text, text
    assert "gh release create" in text, text
    assert "gh release upload" in text, text
    assert "needs:" in text, text


def test_setup_podman_action_is_rootless() -> None:
    assert SETUP_ACTION.is_file(), SETUP_ACTION
    text = SETUP_ACTION.read_text()
    assert "podman" in text, text
    assert "uidmap" in text, text
    assert "apparmor_restrict_unprivileged_userns" in text, text
    assert "usermod --add-subuids" in text, text
    assert "podman system migrate" in text, text
    assert "docker" not in text.lower(), text
