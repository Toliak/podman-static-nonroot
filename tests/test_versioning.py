from __future__ import annotations

import re
import shutil
from pathlib import Path

from helpers import ARCH_MAP, REQUIRED_VAR_KEYS, ROOT, VERSION_RE, load_vars, run_tool


def _locked_release() -> str:
    for line in (ROOT / "upstream.lock").read_text().splitlines():
        if line.startswith("PKG_RELEASE="):
            return line.split("=", 1)[1]
    return "1"


def test_default_vars() -> None:
    v = load_vars()
    for key in REQUIRED_VAR_KEYS:
        assert key in v, f"version.sh missing KEY={key}"
    assert v["PKG_NAME"] == "podman-static"
    assert re.fullmatch(r"[0-9a-f]{40}", v["UPSTREAM_REF"]), v["UPSTREAM_REF"]
    assert v["UPSTREAM_VERSION"].startswith("v"), v["UPSTREAM_VERSION"]
    assert VERSION_RE.match(v["PKG_VERSION"]), v["PKG_VERSION"]
    assert v["PKG_VERSION"] == v["UPSTREAM_VERSION"][1:].split("-", 1)[0]
    assert v["PKG_RELEASE"].isdigit()
    assert v["PKG_RELEASE"] == _locked_release()
    assert v["PLATFORM"] == "linux/amd64"
    assert v["ARCH"] == "amd64"


def test_upstream_pin_has_single_source() -> None:
    v = load_vars()
    paths = [
        ROOT / "Makefile",
        ROOT / "Containerfile",
        ROOT / ".github" / "workflows" / "release.yml",
        *sorted((ROOT / "scripts").glob("*.sh")),
        *sorted((ROOT / "tests").glob("*.py")),
    ]
    for path in paths:
        text = path.read_text()
        assert v["UPSTREAM_REF"] not in text, f"duplicated pin in {path}"
        assert v["UPSTREAM_VERSION"] not in text, f"duplicated version in {path}"


def test_default_arch_map_and_filenames() -> None:
    v = load_vars()
    assert v["ARCH_DEB"] == ARCH_MAP["amd64"]["deb"]
    assert v["ARCH_RPM"] == ARCH_MAP["amd64"]["rpm"] == "x86_64"
    assert v["ARCH_PKG"] == ARCH_MAP["amd64"]["pkg"] == "x86_64"
    base = f"{v['PKG_NAME']}-{v['PKG_VERSION']}-{v['PKG_RELEASE']}"
    deb_base = f"{v['PKG_NAME']}_{v['PKG_VERSION']}-{v['PKG_RELEASE']}"
    assert v["DEB_FILE"] == f"{deb_base}_{v['ARCH_DEB']}.deb"
    assert v["RPM_FILE"] == f"{base}.{v['ARCH_RPM']}.rpm"
    assert v["PKG_FILE"] == f"{base}-{v['ARCH_PKG']}.pkg.tar.zst"


def test_describe_override_distance() -> None:
    v = load_vars({"PODMAN_STATIC_DESCRIBE": "v6.3.2-4-gabc1234"})
    assert v["PKG_VERSION"] == "6.3.2"
    assert v["PKG_RELEASE"] == "4"
    assert VERSION_RE.match(v["PKG_VERSION"])


def test_describe_bare_tag_release_one() -> None:
    v = load_vars({"PODMAN_STATIC_DESCRIBE": "v1.2.3"})
    assert v["PKG_VERSION"] == "1.2.3"
    assert v["PKG_RELEASE"] == "1"


def test_env_fallback_to_podman_version() -> None:
    v = load_vars(
        {
            "PODMAN_STATIC_GIT": "false",
            "PODMAN_STATIC_PODMAN_VERSION": "v6.5.1",
        }
    )
    assert v["PKG_VERSION"] == "6.5.1"
    assert v["PKG_RELEASE"] == _locked_release()
    assert "6.5.1" in v["DEB_FILE"]


def test_upstream_pin_env_override() -> None:
    ref = "a" * 40
    v = load_vars(
        {
            "UPSTREAM_REPO": "https://example.invalid/repo",
            "UPSTREAM_VERSION": "v9.8.7",
            "UPSTREAM_REF": ref,
        }
    )
    assert v["UPSTREAM_REPO"] == "https://example.invalid/repo"
    assert v["UPSTREAM_VERSION"] == "v9.8.7"
    assert v["UPSTREAM_REF"] == ref
    assert v["PKG_VERSION"] == "9.8.7"


def test_platform_arm64_arch_map() -> None:
    v = load_vars({"PLATFORM": "linux/arm64"})
    assert v["ARCH"] == "arm64"
    assert v["ARCH_DEB"] == "arm64"
    assert v["ARCH_RPM"] == "aarch64"
    assert v["ARCH_PKG"] == "aarch64"
    assert ARCH_MAP["arm64"] == {"deb": "arm64", "rpm": "aarch64", "pkg": "aarch64"}


def test_single_key_mode() -> None:
    expected = load_vars()
    version = run_tool("bash", "scripts/version.sh", "PKG_VERSION")
    assert version.stdout.strip() == expected["PKG_VERSION"]
    arch = run_tool("bash", "scripts/version.sh", "ARCH")
    assert arch.stdout.strip() == "amd64"


def _lock_project(tmp_path: Path, release: str = "3") -> Path:
    root = tmp_path / "project"
    (root / "scripts").mkdir(parents=True)
    shutil.copy2(ROOT / "scripts" / "version.sh", root / "scripts" / "version.sh")
    (root / "upstream.lock").write_text(
        "# test lock\n"
        "UPSTREAM_REPO=https://example.invalid/repo\n"
        "UPSTREAM_VERSION=v1.2.3\n"
        f"UPSTREAM_REF={'a' * 40}\n"
        f"PKG_RELEASE={release}\n"
    )
    return root


def test_lock_release_override(tmp_path: Path) -> None:
    root = _lock_project(tmp_path)
    v = load_vars(root=root)
    assert v["PKG_VERSION"] == "1.2.3"
    assert v["PKG_RELEASE"] == "3"
    assert v["USER_FILE"] == "podman-static-1.2.3-3-amd64-user.tar.gz"


def test_describe_and_env_release_precedence(tmp_path: Path) -> None:
    root = _lock_project(tmp_path)
    bare = load_vars({"PODMAN_STATIC_DESCRIBE": "v1.2.3"}, root=root)
    assert bare["PKG_RELEASE"] == "1"
    distance = load_vars({"PODMAN_STATIC_DESCRIBE": "v1.2.3-5-gabc1234"}, root=root)
    assert distance["PKG_RELEASE"] == "5"
    override = load_vars({"PKG_RELEASE": "9"}, root=root)
    assert override["PKG_RELEASE"] == "9"


def test_invalid_lock_release_rejected(tmp_path: Path) -> None:
    root = _lock_project(tmp_path, release="two")
    result = run_tool(
        "bash",
        str(root / "scripts" / "version.sh"),
        env={"PKG_RELEASE": "", "UPSTREAM_VERSION": "", "UPSTREAM_REF": "", "UPSTREAM_REPO": ""},
        cwd=root,
        check=False,
    )
    assert result.returncode != 0
    assert "invalid PKG_RELEASE" in result.stderr


def test_bump_upstream_resets_release(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    run_tool("git", "-C", str(repo), "init", "-q")
    run_tool(
        "git",
        "-C",
        str(repo),
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "init",
    )
    run_tool("git", "-C", str(repo), "tag", "v1.2.3")
    ref = run_tool("git", "-C", str(repo), "rev-parse", "HEAD").stdout.strip()
    lock = tmp_path / "upstream.lock"
    lock.write_text(
        f"UPSTREAM_REPO={repo}\nUPSTREAM_VERSION=v1.2.2\nUPSTREAM_REF={'b' * 40}\nPKG_RELEASE=4\n"
    )
    run_tool(
        "bash",
        str(ROOT / "scripts" / "bump-upstream.sh"),
        "--no-verify",
        "v1.2.3",
        env={
            "UPSTREAM_LOCK": str(lock),
            "UPSTREAM_REPO": "",
            "UPSTREAM_VERSION": "",
            "UPSTREAM_REF": "",
            "PKG_RELEASE": "",
        },
    )
    text = lock.read_text()
    assert f"UPSTREAM_REPO={repo}" in text
    assert "UPSTREAM_VERSION=v1.2.3" in text
    assert f"UPSTREAM_REF={ref}" in text
    assert "PKG_RELEASE=1" in text
