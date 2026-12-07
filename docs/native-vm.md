# Disposable ARM64 native-interface runtime test

`tools/native_vm.py` prepares a small initramfs and boots the selected native
candidate Linux `Image` with QEMU's ARM64 `virt` machine. Its PID 1 actually
executes `tests/native/access-token-selftest.c` and `tests/native/hdf-selftest.c`
as separate children inside that machine with `--disposable-test-kernel`.
It never executes either self-test on the host or a
phone, downloads firmware, loads stock images or attaches a block device.

The test mutates access-token identity and permission-cache state in a fresh
guest kernel and tests real minimal-HCS HDF registration, manager queries,
listener state and bounded transport errors. A pass is evidence for these
tested candidate interfaces under QEMU. It is not evidence of physical Tapas boot, working hardware drivers,
commercial HarmonyOS 7 ABI compatibility, Binder cross-process/nested/one-way
identity propagation, or a working product image.

## Required inputs

Use a Linux host with Python 3, `qemu-system-aarch64`, an ARM64 cross compiler
and static target libc. On a disposable Ubuntu CI runner, the relevant packages
are `qemu-system-arm gcc-aarch64-linux-gnu libc6-dev-arm64-cross`. The harness
does not install packages. It compiles guest programs with `-static -no-pie
-std=c11 -Os -Wall -Wextra -Werror` and rejects non-AArch64 or dynamically
linked output before making an initramfs.

Supply the native candidate's real, uncompressed ARM64 `Image`, unchanged
final `.config`, generated `.hmos-native-stack.json`, and that kernel build's
exported UAPI include tree. Current admission also requires the exact captured
common-provider manifest/patches, ACK and SoC source receipts, and both complete
C/header snapshots in the baseline artifact layout. `--provider-evidence-root`
selects that admitted artifact root; it does not accept a declaration in place
of those files. See `pdr-provider-port.md`. For example, after a successful native
build and its baseline artifact collection:

```sh
common="$BUILD_ROOT/k618/ws/common"
out="$BUILD_ROOT/k618/out-gki"
make -C "$common" O="$out" ARCH=arm64 \
  INSTALL_HDR_PATH="$ARTIFACTS/exported-uapi" headers_install

python3 tools/native_vm.py prepare \
  --kernel "$out/arch/arm64/boot/Image" \
  --config "$out/.config" \
  --stack-receipt "$common/.hmos-native-stack.json" \
  --uapi-include "$ARTIFACTS/exported-uapi/include" \
  --provider-evidence-root "$ARTIFACTS" \
  --cc aarch64-linux-gnu-gcc \
  --output "$ARTIFACTS/native-vm-bundle" \
  --disposable-test-kernel

python3 tools/native_vm.py run \
  --bundle "$ARTIFACTS/native-vm-bundle" \
  --output "$ARTIFACTS/native-vm-run" \
  --qemu qemu-system-aarch64 --timeout 180 \
  --disposable-test-kernel
```

Both output directories must be absent, with existing parents. Existing paths
and symlinks are refused. Failed preparation may leave compile diagnostics in
its newly created directory; use a new explicit output path after correcting
the cause. No kernel configuration option is silently enabled or changed.

The native stack receipt must match the current checksum-pinned reviewed patch
manifest, and its required config symbols must remain built in. The VM also
requires built-in ARM64/OF/PSCI, initrd/ELF, procfs/sysfs/tmpfs, PL011 and its
console, and SELinux DEVELOP support. `CONFIG_ANDROID_BINDER_DEVICES` must
include `binder`; the Rust Binder alternative must remain disabled as required
by the candidate stack. The unchanged `CONFIG_ANDROID_BINDERFS` selects the
guest's Binder backend through the recorded `HMOS_VM_BINDERFS=0/1` compile
argument. Preparation records that backend, and run admission rechecks the
metadata against the actual configuration. A forced kernel command line is refused.

Current native series metadata includes the separate PDR provider requirement.
Its selection changes the stack digest while leaving all eight native patch
bodies unchanged. Native/config inspection and sparse application carry only
the declaration; real preparation and bundle admission verify both actual
source receipts and full snapshots against the current manifest. The host
bundle's exact nineteen-member map includes these nine additional source
inputs, while the guest initramfs remains unchanged. Source verification does
not establish PDR compilation, symbol CRC closure or runtime. Earlier eight-
patch no-PDR build/VM checkpoints remain historical evidence and cannot admit
the newly selected common port; use their recorded harness for reproduction.

## Guest initialization and policy boundary

The initramfs is an ordinary deterministic uncompressed `newc` archive built
by Python. It contains three static executables, directories, a console/null
device specification and a random per-preparation marker. Packing creates no
host device nodes. Its bytes and every selected runtime artifact are hashed in
`prepare.json`; all hashes and the archive composition are rechecked before
QEMU starts. HDF's source and executable are mandatory bundle members; an older
bundle cannot silently omit that test. PID 1 and the HDF executable are compiled
with the same private nonce.

The compiled PID 1 checks its PID, AArch64 machine and private initramfs marker
before mounting anything. It requires the disposable boot argument and QEMU
virt's device-tree compatible string. It mounts procfs, sysfs and memory-backed
`/dev` and `/tmp`. Because the unchanged GKI configuration disables devtmpfs,
it obtains the actual major/minor numbers from
`/sys/class/misc/access_token_id/dev`, `/sys/class/hdf/dev_mgr/dev` and
`/sys/class/hdf/hdf_kevent/dev` before creating the corresponding nodes in
guest tmpfs. It creates `/dev/hdf` only inside that guest mount. The HDF child
independently compares its opened character nodes against the real sysfs numbers.

Binder uses its actual configured backend. With Binderfs disabled, the guest
uses `/sys/class/misc/binder/dev` in the same way. With Binderfs enabled, this
ACK deliberately omits static misc Binder registration. The guest mounts
filesystem type `binder` at `/dev/binderfs`, with NOSUID and NOEXEC but not
NODEV. The exact ACK's `binderfs_fill_super()` automatically creates the
configured `binder,hwbinder,vndbinder` names. Its same-revision documentation
and Kconfig help saying that only `binder-control` initially exists are stale
relative to that implementation. No `BINDER_CTL_ADD` is needed for this config.
The guest opens the actual `binder` node with `O_NOFOLLOW`, checks its character
type and Binderfs superblock magic, closes it, then creates the relative alias
`/dev/binder -> binderfs/binder` inside guest tmpfs. Copying a Binderfs device
number into a tmpfs `mknod` would lose the inode-private Binder device context;
the alias preserves the real inode. Any mount, open, identity or alias failure
stops the test. The magic constant is compiled from the selected kernel's
exported `linux/magic.h`; no major/minor number is guessed.

This disposable VM deliberately loads no SELinux policy and passes
`enforcing=0`. The inspected GKI config has SELinux DEVELOP enabled but
SELINUX_BOOTPARAM disabled, so `selinux=0` would not be a reliable control.
PID 1 mounts selinuxfs and verifies its actual enforcing value is zero before
running the test. This is an explicit permissive VM test, not a demonstration
of SELinux enforcement or authorization under the donor policy. The production
kernel config remains unchanged.

The machine is fixed to `virt`, `cortex-a57`, software TCG, 1 GiB RAM and two
virtual CPUs. It uses PL011 serial output, `-nodefaults`, no network interface,
no monitor, no disks and `-no-reboot`. It does not use a target phone, KVM,
donor binaries or target firmware.

## Pass and failure evidence

The token/Binder child has a 90-second alarm; the HDF child has a 30-second alarm
before `execve` and its own 20-second alarm after VM admission. Both run directly
under PID 1, sequentially. PID 1 records the test name and raw wait status on
failure and emits separate nonce-bound `TOKEN_CHILD_PASS` and `HDF_CHILD_PASS`
markers only after each child exits normally with status zero. Its final PASS
and poweroff request occur after both children pass. The host default timeout
is 180 seconds, configurable only within 10–600 seconds; exceeding the timeout
or monitored 8 MiB console-log allowance kills the disposable QEMU process
group and fails the test.

A successful result requires all of:

- Exactly one matching guest START, token/cache self-test PASS, donor/legacy
  Binder reply-layout self-test PASS, token child-exit marker, HDF self-test
  PASS, HDF child-exit marker, final PASS and POWEROFF marker, in that order.
  The Binder ABI PASS includes reserved-zero checks and verifies that the
  unimplemented SPM ioctl reports unsupported. Neither a printed HDF PASS
  without successful child exit nor an early final PASS can satisfy the parser.
- The kernel's `reboot: Power down` message after the guest POWEROFF request.
- QEMU exit status zero, without timeout, excessive log output, a guest FAIL
  marker or a recognized kernel panic/Oops/BUG message.

The host never interprets a compiler success, an early serial banner, a marker
for another nonce, or a timeout as a runtime pass. `console.log` and
`result.json` retain the selected Image/config/guest hashes, command line,
independent child-result decisions and failure reasons. `hdf_core_test_passed`
requires the full VM success protocol; `hdf_queued_system_events_tested` and
`hdf_pm_completion_tested` remain false. `prepared-not-run` remains distinct
from runtime `passed`. All physical-device, full-ABI, driver and enforcement
claims remain false even when this narrow VM test passes.

The HDF test parses actual manager SBuf replies and checks the real minimal HCS
service/device identities and matching IDs. It exercises all six legacy ioctl
numbers, two-open listener state, raw HDF error values, malformed pointers and
sizes and kevent invalid-ACK error/untouched-buffer behavior. A successful
queued-ACK reply is outside the current basic test.
It does not produce a queued 24-byte system event, exercise event resize error
208, trigger power transitions or establish synchronous PM acknowledgement.
See `hdf-runtime-test.md` for the exact source-derived checks and boundaries.

## Manual GitHub Actions workflow

The `pm_cycle` input defaults to false, preserving the basic test below.
Opting in adds a separate real HDF PM freezer guest **after** this basic VM
passes. Its separate launcher revalidates the basic receipt/console and uses
identical Image/config/stack bytes; see `hdf-pm-test.md`. PM preparation or a
basic PASS cannot establish that separate guest's PM runtime result.

Run `.github/workflows/native-vm.yml` with the decimal `run_id` of a completed,
successful `kernel-baseline.yml` run in this same repository. That source build
must have selected `native_abi: true` and must have used the current reviewed
native patch stack. The source run can predate the VM workflow commit only when
its stack receipt still matches the current manifest and patch hashes. The
current eight-patch series refuses older two-patch candidates and the four-patch
checkpoint below. That checkpoint remains evidence for its original stack; it
cannot validate the added queue/receipt/origin/kevent layers. Reproduce the
historical test with its recorded harness commit rather than weakening current
admission. Any patch or stack-identity change requires a fresh kernel.

The workflow uses the GitHub Actions API to require the expected repository,
source repository, workflow path, manual event, successful completion, run ID
and source commit. It selects exactly one nonexpired
`baseline-SCOPE-RUN_ID-not-a-rom` artifact, then downloads that artifact from the
same repository and source run with read-only Actions permissions. It rejects
ambiguous artifacts instead of choosing an arbitrary rerun. The source artifact
must include the newer `run-scope.json` fields `run_id`, `repository`, `workflow`
(`kernel-baseline.yml`), `commit`, `scope`, `native_abi_candidate: true` and
the matching `required_common_provider` identity.
Artifacts made before those fields were recorded must be rebuilt.

Before installing the VM tools or compiling guest programs, the workflow
verifies `SHA256SUMS` against every downloaded file, refuses unsafe/duplicate
checksum paths and symlinks, and checks run metadata against the API selection.
It then verifies the actual Image header, unchanged final config, exported UAPI
headers and native receipt using the checked-out harness's current stack rules.
The source SHA and the harness SHA are recorded separately. Hashes establish
which bytes were tested; they do not independently authenticate firmware or
establish commercial HarmonyOS compatibility.

The disposable Ubuntu runner installs `qemu-system-arm`,
`gcc-aarch64-linux-gnu` and `libc6-dev-arm64-cross`, then invokes the same
`prepare` and `run` interfaces shown above. The QEMU process has a 180-second
harness deadline, a five-minute step deadline and a twenty-minute job deadline.
There is no config regeneration or kernel rebuild in this workflow. No phone,
proprietary donor userspace or firmware is executed.

The `native-vm-WORKFLOW_RUN_ID-not-device-proof` artifact is uploaded with
`if: always()` and includes available API source metadata, the selection and
validation receipts, prepared Image/config/guest hashes, compile diagnostics,
VM result and console log, including on a failed guest test. Preparation failure
or missing VM results remain distinct from a runtime pass. This explicitly
permissive, no-policy VM test demonstrates neither security enforcement nor
physical Tapas runtime support.

## Local validation boundary

Unit fixtures exercise archive content/device encoding, architecture and static
ELF rejection (including HDF), shared nonce compilation, reviewed-stack/config
requirements, output preservation and independent child success/failure parsing
without booting a VM. `vm-init.c` can be checked with
`cc -std=c11 -Wall -Wextra -Werror -c tests/native/vm-init.c -o NEW_OBJECT`;
that compiles only and does not run it. A real runtime result requires the
separate QEMU command above and its retained evidence.
`tests/test_vm_workflow.py` executes the actual inline workflow admission scripts
against local fixtures, including foreign/failed runs, stale stack receipts,
false native metadata, source/run mismatches, tampering and unsafe checksum
paths. Its Image fixture is never booted.

`tests/test_vm_binder_device.py` compiles the actual guest Binder-selector
function in both backend modes with explicit host syscall fixtures. It checks
mount flags and ordering, the real-node/relative-alias paths, non-character and
wrong-filesystem rejection and syscall failures. Both complete guest variants
also compile without running. These fixtures are not a Binderfs runtime pass.

## Recorded first runtime attempt

Native source run `47777240874` successfully built the then-current four-patch
candidate with HDF patch digest `0960dd91…`. All 1,046 artifact checksums and
the actual current-stack admission passed locally and in VM run `47783328294`.
The selected Image SHA-256 is
`8c5239e0783cdc2a7e946564895ef80f1a7ae3316cc40e35131ecd97fb1d2c33`.
The VM workflow initially could not dispatch because job-level environment
expressions incorrectly used `runner.temp`. Commit `a16facb` moved directory
selection into a shell step; the real run then passed source verification,
dependency installation and static guest compilation.

That first VM boot reached `/init`; the console records HDF class registration,
the real `dev_mgr`, `hdf_kevent` and `devsvc_mgr` nodes and the HDF PM task queue.
PID 1 then correctly failed at `/sys/class/misc/binder/dev` with errno 2: its
old static-only expectation did not match the unchanged `BINDERFS=y` kernel.
Neither self-test child ran, and the result remains **failed**, despite orderly
QEMU poweroff with status zero. The config-selected Binderfs handling above
repairs that harness assumption and requires a separate fresh VM result.
Kernel boot observations are not a passing token/Binder/HDF test or Tapas boot.

## Verified interface checkpoint

VM run `47784977543`, using harness commit `4a8fa552c0a9293afff0af5eb14d7fbe05a6aded`
and the unchanged Image/config from source run `47777240874`, passed at
`2026-12-07T08:57:21Z`. Both real guest children exited zero. The console
contains the token/cache and donor/legacy Binder reply-layout PASS results,
HDF node identity and actual manager enumeration, listener/error checks, both
nonce-bound child-exit markers, final PASS and orderly kernel poweroff. QEMU
exited zero after 1.403 seconds without timeout or log-limit failure.

The artifact was downloaded once to `local/builds/47784977543/`. All ten
prepared bundle hashes, selected native stack/config and exact initramfs
composition were rechecked; the preparation and 24,892-byte console digests
matched the result. Re-evaluating that actual retained console with the host
protocol parser independently returned PASS. Console SHA-256:
`3271d88a5854a7554fdb45c4adadda4e7ebee056f5abccc90544a47ce851aa57`.
The structured record is `provenance/native-vm-47784977543.json`.

This proves only the enumerated interfaces in the disposable permissive guest.
It does not prove queued system-event payloads, PM acknowledgement, concurrency,
Binder cross-process identity propagation, SELinux enforcement, donor userspace,
Tapas drivers or a booting HarmonyOS 7 product. The separate event-delivery
patches were absent from this tested kernel. They are now selected in the
eight-patch source series; its separate compiler/runtime results are recorded
below and in `hdf-event-integration.md`.

## Eight-patch basic and separate PM checkpoint

Source run `47799487292` compiled current stack
`17153677f732ec248977327189f61eb2a8b1b80646091a1756123273ddf1993f` at
`673f512936852ed950fc1476c06d1edd20ff052e`. All 77 HDF units and full first-stage
kernel build passed. All 1,046 retained file checksums passed locally. Image
SHA-256 is `c5f4b9c659b3ae7e86b7dc1e587e0b0ceab39f8bf15438b9ec1a2f1bf5ba649e`;
its final config stays `52c3763e1174f5398aeedd6ff97fa38910422b067a175f9ae6fd6f15fcc03bde`.

VM run `47804503664`, harness `b3f46dff696283f6b75449828f608272dfa01fa4`,
passed the basic test and explicit `pm_cycle=true` stages on that identical
Image/config/stack. Each started a fresh VM with a separate nonce/initramfs.
Basic QEMU elapsed 1.503 seconds, PM 1.504; both exited zero without host
timeout/log limit. Exact bundle hashes, current guest sources, executables,
archive composition, prerequisite basic proof, and both actual console hashes
were rechecked locally. Both consoles independently parsed as PASS.

Basic console: 23,709 bytes, SHA-256
`831bd2d330a5308391b4a2d03e4d30639ab4150c1f291818b87ce61e7d5c90d1`.
PM console: 22,717 bytes, SHA-256
`b9a5c184b0a3a0ddb4126e4a223c007cb28c88b0bd976a557891276da001c93e`.
The structured records are `provenance/native-kernel-47799487292.json` and
`provenance/native-vm-47804503664.json`.

The PM guest exercised a real PREPARE event, error-208 resize/retry, same-open
CONSUMED receipt ACK with empty reply, asynchronous resume, writer success and
restored mode. It did not exercise the device/platform suspend path. The basic
invalid-zero ACK remains an error case, separate from this valid ACK. These
results do not cover multiple recipients, overflow/cancellation, races,
timeout veto, enforced policy, physical Tapas drivers or commercial userspace.
