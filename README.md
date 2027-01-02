# podman-static-nonroot

Builds `.deb`, `.rpm` and Arch `.pkg.tar.zst` packages plus a relocatable
non-root tarball of the statically linked (musl) rootless podman binaries from
`mgoltzsche/podman-static`. Task 1 is packaging; Task 2 is the `$HOME`-scoped
user tarball with `install.sh`/`uninstall.sh`. Tagged releases are published by
GitHub Actions.

Upstream source is **fetched at build time** inside `Containerfile` — it is not
vendored in this repository. Everything that does build work runs in **podman**
containers; docker is never used.

Packages install to the same absolute paths upstream uses (`/usr/local`,
`/etc/containers`); they contain NO runtime deps and NO maintainer scripts.

## Prerequisites

- `make`, `bash`, `podman` (rootless), network.
- Nothing else on the host: nfpm, pytest/ruff, shellcheck, `ar`, `rpm`, `zstd`,
  and `bsdtar` all live in the tooling image.
- NO `docker`, NO `buildx`, NO `~/.local/bin/docker` shim.

## Quickstart

```sh
make tools-image       # build the tooling image (cached after first run)
make all               # pack the synthetic fixture + test + lint, all in podman
make pack-fixture      # fixture packages + user tarball into out/ only
make pack-user         # relocatable non-root tarball only
make print-vars        # show derived VERSION/RELEASE/ARCH and paths
make bump-upstream VERSION=vX.Y.Z  # repin upstream.lock, then fetch + test
make clean             # rm -rf out/ .cache/rootfs
```

Real packages (opt-in, heavier — compiles the upstream static binaries):

```sh
make fetch             # fetch pinned upstream into .cache/upstream/
make build             # podman build of upstream Dockerfile -> out/asset/...
make pack              # 3 packages + user tarball -> out/ (+ SHA256SUMS)
```

If an upstream clone is blocked by your network, pass an opt-in proxy (also
honors standard `ALL_PROXY` / `HTTPS_PROXY` / `HTTP_PROXY` env vars):

```sh
make build PROXY=socks5://127.0.0.1:23133
```

When `PROXY` is set, podman builds use `--network=host` so a `127.0.0.1` proxy is
reachable inside RUN steps. With no proxy the build command is plain
`podman build` and its layer cache is preserved.

`make pack-deb` / `make pack-rpm` / `make pack-pkg` build one format;
`make checksums` rewrites `out/SHA256SUMS`; `make distclean` also removes `.cache/`.
`make print-release-assets` prints the 8 artifacts (4 formats x 2 arches) +
`SHA256SUMS` consumed by the release workflow.

`make register-qemu` is opt-in host binfmt registration for arm64 cross-builds;
rootless `--privileged` may not be able to register `binfmt_misc` (may need host
root). amd64 is native and the default.

## How it works

| Step | Command | podman operation |
| --- | --- | --- |
| Fetch upstream | `make fetch` | `podman build -f Containerfile ... -o type=local` |
| Compile binaries | `make build` | `podman build -f .cache/upstream/Dockerfile --target tar-archive -o type=local` |
| Stage + pack + test | `make pack`, `make all` | `podman run` of the tooling image |

`upstream.lock` keeps the only copy of `UPSTREAM_REPO`, `UPSTREAM_REF` (the exact
commit, full 40-char SHA — GitHub requires it for `git fetch origin <sha>`) and
`UPSTREAM_VERSION` (the stamped package version). `make fetch` verifies the
fetched `Dockerfile`'s `ARG PODMAN_VERSION` agrees. Bump with
`make bump-upstream VERSION=vX.Y.Z`; only `upstream.lock` changes.

`podman build -o type=local` replaces `docker buildx build --output type=local`:
no builder, no `create-builder`. Rootless bind mounts use `--userns=keep-id`.

## out/ layout

```
out/
├── asset/podman-linux-<ARCH>/                          staged tree (usr/local/, etc/containers/, README.md)
├── nfpm-<ARCH>.yaml                                    rendered nfpm config
├── podman-static_<VERSION>-<RELEASE>_<ARCH_DEB>.deb
├── podman-static-<VERSION>-<RELEASE>.<ARCH_RPM>.rpm
├── podman-static-<VERSION>-<RELEASE>-<ARCH_PKG>.pkg.tar.zst
├── podman-static-<VERSION>-<RELEASE>-<ARCH>-user.tar.gz
└── SHA256SUMS
```

`.cache/` holds the fetched upstream tree (`upstream/`) and the exported rootfs
(`rootfs/`); both are gitignored.

## Naming / version scheme

VERSION/RELEASE come from `upstream.lock`: `UPSTREAM_VERSION` (`vX.Y.Z` ->
`X.Y.Z`) and `PKG_RELEASE` (default `1`), kept in sync with the fetched upstream
`Dockerfile` by `make fetch`. Packaging-only re-releases keep the upstream version
and bump `PKG_RELEASE` in the lock. `ARCH` is `amd64` or `arm64`; per-format arch:

| Format | Filename | ARCH (amd64 / arm64) |
| --- | --- | --- |
| deb | `podman-static_<V>-<R>_<ARCH_DEB>.deb` | `amd64` / `arm64` |
| rpm | `podman-static-<V>-<R>.<ARCH_RPM>.rpm` | `x86_64` / `aarch64` |
| archlinux | `podman-static-<V>-<R>-<ARCH_PKG>.pkg.tar.zst` | `x86_64` / `aarch64` |
| user tarball | `podman-static-<V>-<R>-<ARCH>-user.tar.gz` | `amd64` / `arm64` |

`make print-vars` prints the exact filenames for the current pin.

## Install

```sh
apt install "./out/$(bash scripts/version.sh DEB_FILE)"          # Debian / Ubuntu
dnf install "./out/$(bash scripts/version.sh RPM_FILE)"          # Fedora / RHEL
pacman -U "./out/$(bash scripts/version.sh PKG_FILE)"            # Arch Linux
```

Use the matching per-arch filename for your machine. The packages contain no
maintainer scripts, so the host setup below is **not** performed automatically;
it is required for rootless operation and must be done by an administrator (or
by you on a machine you control).

### Rootless prerequisites (all install methods)

The statically linked binaries are self-contained, but rootless podman still
relies on a few host facilities. Install them with your distro's package
manager:

| Distro | Command |
| --- | --- |
| Debian / Ubuntu | `sudo apt install uidmap nftables util-linux` |
| Fedora / RHEL | `sudo dnf install shadow-utils nftables util-linux` |
| Arch Linux | `sudo pacman -S shadow nftables util-linux` |

- **`newuidmap` / `newgidmap`** must be privileged to map subordinate UID/GID
  ranges. Verify the distro binaries carry the setuid bit or file capabilities:

  ```sh
  ls -l "$(command -v newuidmap)" "$(command -v newgidmap)"
  getcap "$(command -v newuidmap)" "$(command -v newgidmap)"
  ```

  A setuid-root binary (`-rwsr-xr-x root root`) or `cap_setuid=ep` /
  `cap_setgid=ep` capabilities are both sufficient. Do **not** copy or
  `chmod u+s` your own copies: setuid only takes effect when the file is owned
  by root, which a user-scoped install cannot arrange.

- **Subordinate UID/GID delegation** gives your user a range to map container
  IDs onto:

  ```sh
  sudo sh -c "echo $(id -un):100000:200000 >> /etc/subuid"
  sudo sh -c "echo $(id -gn):100000:200000 >> /etc/subgid"
  grep "^$(id -un):" /etc/subuid /etc/subgid   # verify; do not add twice
  ```

- **Unprivileged user namespaces** must be enabled. The
  `kernel.unprivileged_userns_clone` knob exists on Debian/Ubuntu (absent
  elsewhere means the feature is enabled); if it reports `0`, enable it
  persistently:

  ```sh
  echo 'kernel.unprivileged_userns_clone=1' | sudo tee /etc/sysctl.d/99-podman.conf
  sudo sysctl --system
  ```

- **AppArmor** (Ubuntu >= 23.10): the distro profile only matches
  `/usr/bin/podman`, so the first run can fail with `reexec: Permission denied`.
  Extend it to the packaged path:

  ```sh
  sudo sed -Ei 's!^profile podman /usr/bin/podman !profile podman /usr/{bin,local/bin}/podman !' /etc/apparmor.d/podman
  ```

- **`/dev/fuse`** is needed only for the bundled `fuse-overlayfs` fallback
  (see the non-root user install section); load it with `sudo modprobe fuse` if
  you use that fallback and it is missing.
- **`nftables`** and **`nsenter`** are used by the default netavark network
  stack; both are installed by the commands above.

Then verify the installation:

```sh
podman info
podman run --rm docker.io/library/alpine echo hello
```

The `/usr/bin/docker` symlink shipped inside the package is a payload name for
docker-compatible CLIs — it is NOT a build dependency and has nothing to do with
the docker CLI.

## Non-root install (user tarball)

`make pack-user` emits a relocatable tarball that installs without root into an
absolute, writable prefix (default `$HOME/.local/opt/podman-static`, spaces
allowed). Only files inside the prefix are written; installing as root is
refused.

```sh
tar -xzf "out/$(bash scripts/version.sh USER_FILE)"
./podman-static-user/install.sh --prefix "$HOME/.local/opt/podman-static"
. "$HOME/.local/opt/podman-static/bin/podman-env.sh"
podman --version
podman run --rm docker.io/library/alpine echo hello
"$HOME/.local/opt/podman-static/bin/podman-static-uninstall.sh"
```

The installer generates `etc/containers/{containers.conf,storage.conf}` from
`@PREFIX@` templates, wires the bundled helpers/runtimes/seccomp explicitly, and
records every installed file in `.podman-static/manifest`. Container images and
volumes live under `<prefix>/var` (a dedicated store, never the distro podman
store) and are preserved by uninstall. Uninstall removes only files that are
still unchanged; modified and unrelated files are reported and kept. An
identical reinstall is a no-op; a different release requires uninstall first.

The generated `storage.conf` uses native rootless overlayfs by default
(Linux >= 5.11). For older kernels or filesystems where native overlay mounts
fail, uncomment `mount_program` in `<prefix>/etc/containers/storage.conf` to use
the bundled `fuse-overlayfs` (requires `/dev/fuse`).

The same [rootless prerequisites](#rootless-prerequisites-all-install-methods)
apply. `install.sh` only detects and **warns** about them — it never changes host
policy. Without subuid/subgid delegation and privileged `newuidmap`/`newgidmap`,
podman falls back to a degraded single-UID mapping (containers still run, but
files appear owned by your user and multi-UID images misbehave). systemd units,
quadlet generators and the `docker` alias are **not** part of the user payload.

## Releases

Releases are triggered **only** by pushing a tag. The tag must equal
`v<VERSION>-<RELEASE>` derived from `UPSTREAM_VERSION` and `PKG_RELEASE` in
`upstream.lock`; the workflow fails early if it does not match. Bump the pin
first with `make bump-upstream VERSION=vX.Y.Z` (resets `PKG_RELEASE` to `1`),
commit `upstream.lock`, then tag. For a packaging-only re-release of the same
upstream version, increment `PKG_RELEASE` in `upstream.lock`, commit, and tag
the matching `v<VERSION>-<RELEASE>`.
`.github/workflows/release.yml` then:

1. runs `make all` (fixture pack + pytest + ruff + shellcheck);
2. builds the real upstream binaries and packs all four formats for `amd64`
   (`ubuntu-24.04`) and `arm64` (`ubuntu-24.04-arm`) natively;
3. publishes the 8 artifacts plus a combined `SHA256SUMS` to the GitHub Release.

```sh
eval "$(bash scripts/version.sh)"
git tag "v${PKG_VERSION}-${PKG_RELEASE}"
git push github "v${PKG_VERSION}-${PKG_RELEASE}"
```

The workflow needs no secrets beyond the default `GITHUB_TOKEN` with
`contents: write`. Builds use rootless podman; the runner user is given
subuid/subgid ranges by `.github/actions/setup-podman/action.yml`.

## Not tested

The fast suite packs a synthetic fixture and checks archive structure plus the
`install.sh`/`uninstall.sh` flow; it does **not** run real
`dpkg -i`/`rpm -i`/`pacman -U` installs or a live `podman run`.
