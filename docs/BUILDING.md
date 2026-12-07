# Build and evidence commands

## Portable local checks

Python 3.11+ and Git suffice for `check`, `status`, unit tests and `donor`.
`audit-kernel` also requires kmod/modinfo. Add adb for explicit device collection. No pip dependency.

```sh
python3 tools/hmos.py check
python3 -B -m unittest discover -s tests -v
python3 tools/hmos.py status
```

## Kernel baseline host

Use x86-64 Linux, systemd-run, unified cgroup v2, a usable user systemd manager or
passwordless sudo, at least 16 GiB RAM and 80 GiB recommended free disk. Preflight
requires 40 GiB free and four build CPUs are selected by the dependency. These
are project resource budgets, not measured peak build requirements. The manual
GitHub workflow provisions an `ubuntu-24.04` x86 runner and these dependencies;
no self-hosted runner is required. Its cleanup runs only in that disposable
hosted VM and removes unused preinstalled SDKs/packages before host preflight.

Debian/Ubuntu host packages matching the upstream workflow:

```sh
sudo apt-get update
sudo apt-get install -y build-essential git python3 rsync make bc bison flex   libssl-dev libelf-dev libdw-dev libncurses-dev zlib1g-dev cpio lz4 zstd kmod   zip unzip file binutils systemd util-linux pkg-config erofs-utils python3-zstandard
```

Run the commands in the README in order. Media precedes vendor-modules because
each reruns Gate 4 and resets/cleans common/soc. Running media last would discard
SoC expansion outputs. Full vendor techpack coverage is still incomplete; a
nonzero final audit is an actual gap, not something to silence. The bootstrap fetches the dependency's
pinned ACK, Qualcomm/Xiaomi source bridge, compiler, Rust and support tools;
it also downloads the pinned QEMU package. It does not fetch a Harmony donor.
Every baseline command passes through the dependency's resource-limit wrapper.
Source-selector environment variables are not inherited; KernelSU/SUSFS pins
and timestamps are set explicitly. Fetched repository HEADs/SoC base tree are
checked before compilation and after successful steps. Generated dirty worktrees
are expected; these checks do not authenticate every generated file.
A kernel command refuses source pin drift or a dirty submodule.

Compile stages use a recorded copy of the integration scripts under the dedicated
build root. It pins bindgen's `LIBCLANG_PATH` to the fetched
`clang-r584948c/lib` in all resource-wrapper branches, including after sudo's
environment filtering. A missing pinned library stops the build. Bootstrap
still uses the pristine dependency. With `--native-abi`, the same copy also
applies the native interface stack after upstream transformations and checks
the resulting configuration. Generated script digests are recorded in
`.hmos-overlay.json` and retained by CI. The dependency itself stays pristine.
Actual failed attempts and their narrow corrections are recorded in
[build failures](build-failures.md).

After vendor expansion, `python3 tools/hmos.py kernel audio --build-root
/srv/hmos7-tapas-build` invokes the scoped Qualcomm Bengal/Khaje stage using
the already compiled GKI/SoC configuration and symbols. This action does not
reset or rebuild its prerequisites. Use the same `--native-abi` setting for
every stage in a build root. Its generated entry point passes through the
existing resource wrapper; the copied audio tool and entry point are included
in overlay identity/drift checks. The route excludes the generic techpack
compatibility wrapper and fails on unresolved real compiler/modpost inputs.
See [audio](audio-port.md) and the vendor expansion's
[haptics route](haptics-port.md) for their separate acceptance boundaries.

**Build root ownership:** choose a dedicated empty directory outside this
repository. Upstream bootstrap marks it `.tapas-k618-upstream`; later baseline
gates reset/clean generated source trees within that directory. Do not put
manual work there. Source changes belong in reviewed patches in this repo.
The wrapper rejects existing nonempty roots without the correct marker.

Expected build locations:
- `BUILD_ROOT/k618/out-gki/arch/arm64/boot/Image`
- `BUILD_ROOT/k618/out-gki/.config`, `Module.symvers`, `System.map`
- `BUILD_ROOT/gate4-coverage.json`, `gate4-binding-audit.json`
- `BUILD_ROOT/k618/soc/` and techpack output `.ko` files

`audit-kernel` requires a nonempty Image, release and Module.symvers, passing
Gate 4 reports, then scans the module ELF architecture and vermagic release.
The auditor recomputes final first-stage and vendor_dlkm coverage from the
current outputs, including techpacks, and refuses missing entries. Optional
omissions follow upstream policy, so zero missing is not all-hardware proof.
These checks do not prove symbol CRC closure, native Harmony ABI support or boot.
The upstream gates perform their own narrower module/DT coverage checks.
The auditor always reports `harmonyos7_boot_verified: false`.

## Donor inspection (offline, no binary execution)

```sh
python3 tools/hmos.py donor /absolute/path/to/extracted-donor   --metadata /absolute/path/to/donor-metadata.json
```

Metadata must include `product: "HarmonyOS"`, `major: 7`, `build_id`,
`source`, `package_path` (absolute) and `package_sha256`. The tool verifies
package bytes and inventories ELF class/machine/endianness, PT_INTERP and
SHA-256 for each extracted ELF. Metadata version is an operator declaration;
package identity does not establish authenticity, and the extracted directory
is not cryptographically linked to package contents by this command. Extraction
provenance and official version evidence remain required before adaptation.
It never executes donor programs, extracts archives or redistributes images.
Symlinks are skipped and file count/size budgets are enforced.

## Device collection

```sh
python3 tools/hmos.py collect --serial ADB_SERIAL --output local/tapas-capture.json
```

The serial is mandatory. The script checks ro.product.device is exactly tapas
before collecting read-only properties, uname, partition names and /proc data.
It does not root, unlock, reboot, mount or flash. Permission-denied reads are
retained as failed observations. The output may contain private serial/property
values; local/ is ignored. Do not commit captures without review.

## CI

`validate.yml` runs metadata/source-pin checks and portable regression tests on
push and pull request. Passing it means the workspace is consistent, not that a
kernel or ROM compiled. `kernel-baseline.yml` is manually dispatched on a
GitHub-hosted `ubuntu-24.04` x86 runner. Choose its compile scope:

- `media` (default): the upstream Gate 4 plus display/KGSL compile path.
- `gate4`: first-stage kernel/platform module compile and binding checks.
- `vendor-modules`: Gate 4 plus the public SoC vendor-module expansion.
- `audio`: vendor expansion (including Gate 4), then scoped Qualcomm audio.
- `full`: media followed by vendor expansion and audio, then the strict final artifact
  audit. Any remaining vendor coverage gaps fail this audit.

The workflow avoids a redundant standalone Gate 4 before media/vendor stages,
which already run it. Full scope keeps media before vendor expansion to preserve
the final SoC outputs. Each attempt bootstraps pinned sources freshly; there is
no source cache that could conceal generated or stale input state. The workflow
retains an available Image, modules, config, symvers, coverage reports and logs
for 14 days, including after a compile/audit failure. Check the actual job/step
outcomes and scope: artifact upload does not establish successful compilation,
HarmonyOS 7 integration, hardware boot or full driver support.

The collector now also retains the final SoC `Module.symvers`, generated
`Kbuild`, configuration fragment, `autoconf_vendor.h`, evaluated SoC config,
and available GKI built-in/module-order metadata. Earlier artifacts such as
`47759755122` lack these SoC symbol/config inputs, so they cannot establish
complete external-module CRC closure after download. Matching ELF architecture
and vermagic alone is insufficient. The collector's regression executes its
actual workflow script against fixture files and verifies copied bytes,
module archive membership and every generated checksum.
Audio attempt inventories, evaluated config header, build script, full compile
log and result are also retained. The reproducible pinned source archive is
kept only in the build root; it is not duplicated into the diagnostic artifact.
