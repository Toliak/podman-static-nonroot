from __future__ import annotations

import hashlib
import posixpath
import re
import shutil
import tarfile
from pathlib import Path

from helpers import ROOT, extract_tarball, load_vars, run_tool, user_tarball_path

TOP = "podman-static-user"

TEXT_SUFFIXES: tuple[str, ...] = (".sh", ".in", ".conf", ".json")
TEXT_NAMES: frozenset[str] = frozenset({"README.md", "RELEASE", "LICENSE"})

# `@PREFIX@/etc/containers/...` and `$var/etc/containers/...` are the relocatable
# forms; only a bare absolute `/etc/containers/...` is a hardcoded system path.
SYSTEM_ETC_RE = re.compile(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?/etc/containers")

REQUIRED_MEMBERS: frozenset[str] = frozenset(
    {
        "bin/podman",
        "bin/crun",
        "bin/runc",
        "bin/fuse-overlayfs",
        "bin/fusermount3",
        "bin/pasta",
        "lib/podman/conmon",
        "lib/podman/netavark",
        "lib/podman/aardvark-dns",
        "lib/podman/catatonit",
        "lib/podman/rootlessport",
        "etc/containers/containers.conf.in",
        "etc/containers/storage.conf.in",
        "etc/containers/registries.conf",
        "etc/containers/policy.json",
        "env.sh.in",
        "install.sh",
        "uninstall.sh",
        "README.md",
        "RELEASE",
        "share/seccomp.json",
        "share/bash-completion/completions/podman",
    }
)


def _tarball(artifacts: Path) -> Path:
    return user_tarball_path(artifacts, load_vars())


def _member_map(artifacts: Path) -> dict[str, tarfile.TarInfo]:
    with tarfile.open(_tarball(artifacts), "r:gz") as tf:
        return {member.name: member for member in tf.getmembers()}


def _payload(members: dict[str, tarfile.TarInfo]) -> dict[str, tarfile.TarInfo]:
    prefix = TOP + "/"
    return {name[len(prefix) :]: m for name, m in members.items() if name.startswith(prefix)}


def _read_text(artifacts: Path, name: str) -> str:
    with tarfile.open(_tarball(artifacts), "r:gz") as tf:
        handle = tf.extractfile(name)
        assert handle is not None, name
        return handle.read().decode("utf-8", errors="replace")


def _is_text(rel: str) -> bool:
    return rel.endswith(TEXT_SUFFIXES) or rel in TEXT_NAMES


def _text_members(artifacts: Path) -> list[tuple[str, str]]:
    members = _member_map(artifacts)
    return [
        (name[len(TOP) + 1 :], _read_text(artifacts, name))
        for name, member in members.items()
        if member.isfile() and _is_text(name[len(TOP) + 1 :])
    ]


def test_user_tarball_name(artifacts: Path, tmp_path: Path) -> None:
    v = load_vars()
    tarball = user_tarball_path(artifacts, v)
    assert tarball == artifacts / v["USER_FILE"]
    assert tarball.is_file(), tarball
    assert tarball.name.endswith("-user.tar.gz"), tarball.name
    root = extract_tarball(tarball, tmp_path)
    assert root == tmp_path / TOP and root.is_dir(), root


def test_member_paths_safe(artifacts: Path) -> None:
    for name in _member_map(artifacts):
        assert name == TOP or name.startswith(TOP + "/"), name
        assert not name.startswith("/"), name
        assert not name.startswith("./"), name
        assert ".." not in name.split("/"), name


def test_no_forbidden_payload(artifacts: Path) -> None:
    members = _member_map(artifacts)
    for name in members:
        lowered = name.lower()
        for token in ("systemd", "quadlet", "usr/", "/docker"):
            assert token not in lowered, f"{token} in {name}"
    assert not any(n == TOP + "/usr" or n.startswith(TOP + "/usr/") for n in members)
    assert TOP + "/etc/containers/containers.conf" not in members
    assert TOP + "/etc/containers/storage.conf" not in members


def test_required_members(artifacts: Path) -> None:
    payload = _payload(_member_map(artifacts))
    present = {name for name, m in payload.items() if m.isfile() or m.issym() or m.islnk()}
    missing = REQUIRED_MEMBERS - present
    assert not missing, f"missing required members: {sorted(missing)}"
    if "LICENSE" in payload:
        assert payload["LICENSE"].isfile(), "LICENSE must be a regular file"


def test_network_helper_present(artifacts: Path) -> None:
    payload = _payload(_member_map(artifacts))
    assert "bin/passt" in payload or "bin/pasta" in payload, "missing passt/pasta"
    pasta = payload.get("bin/pasta")
    if pasta is not None and pasta.issym():
        assert pasta.linkname == "passt", f"bin/pasta -> {pasta.linkname}"
        assert "bin/passt" in payload, "bin/pasta symlink target is missing"


def test_avx2_entries_valid(artifacts: Path) -> None:
    payload = _payload(_member_map(artifacts))
    for name in ("bin/passt.avx2", "bin/pasta.avx2"):
        member = payload.get(name)
        if member is not None and member.issym():
            assert member.linkname in {"passt.avx2", "pasta.avx2"}, member.linkname
            assert "bin/" + member.linkname in payload, f"{name} target is missing"


def test_pack_user_pasta_only_layout(tmp_path: Path) -> None:
    assets = tmp_path / "asset"
    shutil.copytree(ROOT / "tests/fixtures/asset", assets, symlinks=True)
    (assets / "usr/local/bin/passt").unlink()
    avx2 = assets / "usr/local/bin/pasta.avx2"
    avx2.write_text("#!/bin/sh\necho fixture pasta avx2\n")
    avx2.chmod(0o755)
    out = tmp_path / "out"
    run_tool(
        "bash",
        "scripts/pack-user.sh",
        env={
            "ASSET_DIR": str(assets),
            "OUT_DIR": str(out),
            "CACHE_DIR": str(tmp_path / "cache"),
            "PLATFORM": "linux/amd64",
            "ARCH": "amd64",
            "PKG_NAME": "",
            "PKG_VERSION": "",
            "PKG_RELEASE": "",
            "UPSTREAM_REPO": "",
            "UPSTREAM_REF": "",
            "UPSTREAM_VERSION": "",
            "PODMAN_STATIC_PACK_USER_QUIET": "1",
        },
    )
    tarball = user_tarball_path(out, load_vars())
    with tarfile.open(tarball, "r:gz") as tf:
        members = {m.name: m for m in tf.getmembers()}
    prefix = TOP + "/bin/"
    assert prefix + "pasta" in members
    assert prefix + "pasta.avx2" in members
    assert prefix + "passt" not in members
    assert members[prefix + "pasta"].isfile()
    assert members[prefix + "pasta.avx2"].isfile()


def test_templates_have_placeholder(artifacts: Path) -> None:
    for rel in (
        "env.sh.in",
        "etc/containers/containers.conf.in",
        "etc/containers/storage.conf.in",
    ):
        text = _read_text(artifacts, f"{TOP}/{rel}")
        assert "@PREFIX@" in text, f"{rel} lacks @PREFIX@"


def test_text_members_have_no_system_paths(artifacts: Path) -> None:
    for rel, text in _text_members(artifacts):
        assert "/usr/local" not in text, f"{rel} hardcodes /usr/local"
        scrubbed = SYSTEM_ETC_RE.sub("", text)
        scrubbed = scrubbed.replace("@PREFIX@/etc/containers", "")
        scrubbed = scrubbed.replace("/etc/containers/policy.json", "")
        assert "/etc/containers" not in scrubbed, f"{rel} hardcodes /etc/containers"


def test_release_file(artifacts: Path) -> None:
    v = load_vars()
    fields: dict[str, str] = {}
    for line in _read_text(artifacts, f"{TOP}/RELEASE").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            fields[key.strip()] = value.strip()
    assert fields["format"] == "1", fields
    assert fields["name"] == "podman-static", fields
    assert fields["version"] == v["PKG_VERSION"], fields
    assert fields["release"] == v["PKG_RELEASE"], fields
    assert fields["arch"] == v["ARCH"], fields


def test_modes_and_no_special(artifacts: Path) -> None:
    members = _member_map(artifacts)
    payload = _payload(members)
    for name, member in members.items():
        assert not (member.isdev() or member.isfifo()), f"special file: {name}"
        assert member.mode & 0o6000 == 0, f"setuid/setgid bit: {name}"
    for rel in ("bin/podman", "lib/podman/conmon", "install.sh", "uninstall.sh"):
        assert payload[rel].mode & 0o111, f"{rel} not executable"
    for rel in (
        "env.sh.in",
        "etc/containers/containers.conf.in",
        "etc/containers/storage.conf.in",
        "README.md",
    ):
        assert not payload[rel].mode & 0o111, f"{rel} must not be executable"


def test_no_absolute_symlinks(artifacts: Path) -> None:
    for name, member in _member_map(artifacts).items():
        if not member.issym():
            continue
        target = member.linkname
        assert not posixpath.isabs(target), f"{name} -> {target} is absolute"
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
        assert not resolved.startswith(".."), f"{name} -> {target} escapes the payload"
        assert resolved == TOP or resolved.startswith(TOP + "/"), f"{name} -> {target} escapes"


def test_user_tarball_in_sha256sums(artifacts: Path) -> None:
    v = load_vars()
    entries: dict[str, str] = {}
    for line in (artifacts / "SHA256SUMS").read_text().splitlines():
        if line.strip():
            digest, name = line.split()
            entries[name] = digest
    user_file = v["USER_FILE"]
    assert user_file in entries, entries
    actual = hashlib.sha256((artifacts / user_file).read_bytes()).hexdigest()
    assert entries[user_file] == actual, user_file
