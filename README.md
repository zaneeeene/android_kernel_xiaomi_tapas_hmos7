# HarmonyOS 7 bring-up for Redmi Note 12 4G (tapas)

**Target: Huawei HarmonyOS 7 / HarmonyOS NEXT. Status: initial engineering
workspace; no HarmonyOS 7 kernel adaptation or bootable system image yet.**

This is a fresh project, separate from previous Tapas projects. It uses the
requested SM6225 integration source as a pinned Git submodule, keeping its
patches, driver sources and upstream attribution intact. It does not rename an
Android build or OpenHarmony release to HarmonyOS 7.

## What exists

- Pinned Linux **6.18.32** ACK + SM6225 reconstruction dependency.
- Reproducible entry points to its first-stage, vendor-module and media builds.
- Host/source preflight, kernel ABI artifact audit, read-only Tapas evidence
  collection, and static ELF inventory of an extracted donor.
- Machine-readable driver matrix and version-specific integration blockers.
- CI for repository validation/tests; a separate manual Linux kernel build.

**Not implemented:** HarmonyOS 7 IPC/token/security adaptation, boot/init
integration, native display/audio/camera/radio HDI services, complete driver
validation, or flashable packaging. A source pin is not a passing kernel build.

## Quick start

```sh
git clone --recurse-submodules https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7.git
cd android_kernel_xiaomi_tapas_hmos7
python3 tools/hmos.py check
python3 -B -m unittest discover -s tests -v
python3 tools/hmos.py status
```

On x86-64 Linux with systemd/cgroup v2 and the documented dependencies:

```sh
python3 tools/hmos.py doctor --build-root /srv/hmos7-tapas-build
python3 tools/hmos.py kernel bootstrap --build-root /srv/hmos7-tapas-build
python3 tools/hmos.py kernel gate4 --build-root /srv/hmos7-tapas-build
python3 tools/hmos.py kernel media --build-root /srv/hmos7-tapas-build
python3 tools/hmos.py kernel vendor-modules --build-root /srv/hmos7-tapas-build
python3 tools/hmos.py audit-kernel --build-root /srv/hmos7-tapas-build
```

These commands build/audit the **Android kernel baseline**, not HarmonyOS 7.
The upstream toolchains run on Linux x86-64; the present ARM Termux host can
run the Python checks and store source but cannot run this native build path.
See [BUILDING](docs/BUILDING.md) for resources, source-reset semantics and outputs.

## Layout

```text
kernel/sm6225/                  pinned requested kernel integration source
profiles/xiaomi/tapas/         device identity, board data, driver matrix
porting/hmos7/                 explicit compatibility requirements and blockers
sources.lock.json              immutable source/reference identities
tools/hmos.py                  build and evidence commands
tests/                         portable regression tests
.github/workflows/             validation and opt-in baseline build
docs/                          requirements, audit, build and next milestones
```

[Original requirements](docs/REQUIREMENTS.md) · [source audit](docs/SOURCE-AUDIT.md)
· [next work](docs/BRINGUP.md) · [driver matrix](profiles/xiaomi/tapas/drivers.json)

No Tapas hardware tests have been performed by this project. No HarmonyOS 7
donor has been supplied or authenticated. No phone partitions are modified
by these tools. Stock 5.15 binary kernel modules cannot be used as substitutes
for modules rebuilt against the selected 6.18 kernel ABI.
