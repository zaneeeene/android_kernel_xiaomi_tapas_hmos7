# Disposable ARM64 native-interface runtime test

`tools/native_vm.py` prepares a small initramfs and boots the selected native
candidate Linux `Image` with QEMU's ARM64 `virt` machine. Its PID 1 actually
executes `tests/native/access-token-selftest.c` inside that machine with
`--disposable-test-kernel`. It never executes the self-test on the host or a
phone, downloads firmware, loads stock images or attaches a block device.

The test mutates access-token identity and permission-cache state in a fresh
guest kernel. A pass is evidence for the tested candidate token/Binder ioctls
under QEMU. It is not evidence of physical Tapas boot, working hardware drivers,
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
exported UAPI include tree. For example, after a successful native build:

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
by the candidate stack. A forced kernel command line is refused.

## Guest initialization and policy boundary

The initramfs is an ordinary deterministic uncompressed `newc` archive built
by Python. It contains the two static executables, directories, a console/null
device specification and a random per-preparation marker. Packing creates no
host device nodes. Its bytes and every selected runtime artifact are hashed in
`prepare.json`; all hashes and the archive composition are rechecked before
QEMU starts.

The compiled PID 1 checks its PID, AArch64 machine and private initramfs marker
before mounting anything. It requires the disposable boot argument and QEMU
virt's device-tree compatible string. It mounts procfs, sysfs and memory-backed
`/dev` and `/tmp`. Because the unchanged GKI configuration disables devtmpfs,
it obtains the actual major/minor numbers from
`/sys/class/misc/access_token_id/dev` and `/sys/class/misc/binder/dev` before
creating those character nodes in guest tmpfs. It never guesses their dynamic
minor numbers or enables fake-success devices.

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

The self-test child has a 90-second alarm. PID 1 records the raw wait status on
failure and emits its nonce-bound PASS only after that child exits normally
with status zero. It then requests kernel poweroff. The host default timeout
is 180 seconds, configurable only within 10–600 seconds; exceeding the timeout
or monitored 8 MiB console-log allowance kills the disposable QEMU process
group and fails the test.

A successful result requires all of:

- Exactly one matching guest START, token/cache self-test PASS, donor/legacy
  Binder reply-layout self-test PASS, child-exit PASS and POWEROFF marker,
  in order. The ABI PASS includes reserved-zero checks and verifies that the
  unimplemented SPM ioctl reports unsupported.
- The kernel's `reboot: Power down` message after the guest POWEROFF request.
- QEMU exit status zero, without timeout, excessive log output, a guest FAIL
  marker or a recognized kernel panic/Oops/BUG message.

The host never interprets a compiler success, an early serial banner, a marker
for another nonce, or a timeout as a runtime pass. `console.log` and
`result.json` retain the selected Image/config/guest hashes, command line,
child-result decision and failure reasons. `prepared-not-run` remains distinct
from runtime `passed`. All physical-device, full-ABI, driver and enforcement
claims remain false even when this narrow VM test passes.

## Manual GitHub Actions workflow

Run `.github/workflows/native-vm.yml` with the decimal `run_id` of a completed,
successful `kernel-baseline.yml` run in this same repository. That source build
must have selected `native_abi: true` and must have used the current reviewed
native patch stack. The source run can predate the VM workflow commit only when
its stack receipt still matches the current manifest and patch hashes. An old
two-patch candidate is refused by the four-patch workflow; it cannot provide
evidence for the newer donor Binder or HDF changes.

The workflow uses the GitHub Actions API to require the expected repository,
source repository, workflow path, manual event, successful completion, run ID
and source commit. It selects exactly one nonexpired
`baseline-SCOPE-RUN_ID-not-a-rom` artifact, then downloads that artifact from the
same repository and source run with read-only Actions permissions. It rejects
ambiguous artifacts instead of choosing an arbitrary rerun. The source artifact
must include the newer `run-scope.json` fields `run_id`, `repository`, `workflow`
(`kernel-baseline.yml`), `commit`, `scope` and `native_abi_candidate: true`.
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
ELF rejection, reviewed-stack/config requirements, output preservation and
success/failure parsing without booting a VM. `vm-init.c` can be checked with
`cc -std=c11 -Wall -Wextra -Werror -c tests/native/vm-init.c -o NEW_OBJECT`;
that compiles only and does not run it. A real runtime result requires the
separate QEMU command above and its retained evidence.
`tests/test_vm_workflow.py` executes the actual inline workflow admission scripts
against local fixtures, including foreign/failed runs, stale stack receipts,
false native metadata, source/run mismatches, tampering and unsafe checksum
paths. Its Image fixture is never booted.
