# HarmonyOS 7 bring-up for Redmi Note 12 4G (tapas)

**Target: Huawei HarmonyOS 7 / HarmonyOS NEXT. Status: source bring-up.
The earlier eight-patch token/Binder/HDF checkpoint passed its first-stage build,
basic ARM64 QEMU interface tests and a separate real queued-event/consumed-ACK
freezer notification cycle. The current source selection adds a two-provider PDR
service extension and six audio patches; its fresh build/runtime checks are
pending. Physical Tapas hardware, complete donor ABI and HarmonyOS 7 system
boot remain unverified.
No bootable HarmonyOS system image yet.**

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
- Hosted Linux CI for real kernel/module compile attempts and retained outputs.
- A reviewable 6.18 access-token/Binder interface patch stack with real permission
  storage and authorization; commercial HarmonyOS 7 ABI validation is pending.
- A real HDF core/OSAL/HCS source port, including manager and kernel-event
  transport, plus the donor's 32/40-byte Binder payloads and SPM negotiation.
- A completely SHA-256-verified HarmonyOS 7 Mate 60 BASE stream and seven
  verified local donor images, with read-only init/HDF contract analysis.
- Verified auxiliary version/preload images with their independent build
  identities recorded; OEM pairing and Tapas storage adaptation remain open.
- A byte-verified public Tapas OTA boot-layout/DT reference, separate from the
  user's unverified partition geometry and board selection.
- A disposable ARM64 VM harness that requires real token/Binder and HDF ioctl
  tests against the selected compiled kernel; the basic and separate real HDF
  PM freezer cycle passed in [run 47804503664](provenance/native-vm-47804503664.json).
- A scoped Tapas GPIO-vibrator source/build route, with error/lifetime fixes;
  its named module compiled in a recorded Android baseline. Haptics operation
  and HarmonyOS integration remain unverified.
- A pinned Bengal/Khaje audio build stage with six reviewed source patches and
  checks of both PDR source variants and built exports. Complete audio compilation
  and module dependency/CRC validation remain pending.

**Remaining:** complete donor IPC/token compatibility, queued-event/PM and HDF
concurrency validation, HarmonyOS 7 security adaptation, boot/init integration, native display/audio/camera/
radio HDI services, complete driver validation, and flashable packaging. A source pin is not a passing kernel build.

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
python3 tools/hmos.py kernel audio --build-root /srv/hmos7-tapas-build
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

No Tapas hardware tests have been performed by this project. The donor BASE
package digest and selected image digests passed; OEM signature authenticity
and hardware compatibility remain unverified. No phone partitions are modified
by these tools. Stock 5.15 binary kernel modules cannot be used as substitutes
for modules rebuilt against the selected 6.18 kernel ABI.


## Common NEXT kernel interface candidate

The opt-in patch stack in `patches/linux-6.18/` adds genuine per-task token
state, authorized token changes, permission bitmaps, Binder identity ioctls,
and HDF manager/event transport. Static inspection of the actual HarmonyOS 7
libraries and pinned primary source establish the 32/40-byte Binder wire
layouts; legacy 16/24-byte commands remain supported. Unsupported SPM is
explicitly reported so the donor selects its legacy permission path.
See [IPC observations](docs/donor-ipc-abi.md) and [HDF source port](docs/hdf-port.md).
Complete ABI and runtime behavior remain unverified. It includes no forced
permissive mode or fabricated verification-success handlers.
The [VM test](docs/native-vm.md) uses an explicit permissive, no-policy guest
and provides no device or enforcement proof. Known parent-token registry gaps
are recorded in [the source investigation](docs/parent-token-registry.md).

```sh
# After ordinary baseline bootstrap, on the Linux build host:
python3 tools/hmos.py kernel gate4 --build-root /srv/hmos7-tapas-build --native-abi
```

An isolated copy injects the checksum-verified patches before gki_defconfig,
selects C Binder and required options, and checks those options after
olddefconfig. Every module must be rebuilt against this configuration. Do not
mix baseline and patched-kernel artifacts. The manual hosted workflow exposes
`native_abi=true` for this compile attempt.

The charger configuration correction for the broader vendor build is recorded
in [vendor recovery](docs/vendor-build-recovery.md). That correction passed the
real vendor compile; the final audit still finds
[95 missing stock module entries](docs/vendor-coverage-gaps.md). Boot-image observations and
the public reference's differing stock hashes are recorded in
[Tapas boot reference](docs/tapas-boot-reference.md).
New driver work is documented in [haptics](docs/haptics-port.md) and
[Qualcomm audio](docs/audio-port.md); source routes and host tests alone do not
close those entries.

For the actual donor candidate and streaming acquisition command, see
[donor research](docs/donor-research-2026-12-06.md). Firmware stays under ignored
`local/`; only source, hashes and research metadata are published.
