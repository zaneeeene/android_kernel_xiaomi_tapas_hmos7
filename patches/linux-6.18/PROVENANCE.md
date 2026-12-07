# Native access-token and Binder sender ABI candidate for ACK 6.18

This is an implementation candidate for a genuine common OpenHarmony/NEXT
interface. Patches 0001/0002 passed the first-stage kernel build in run
`47667025139` at project commit `46d23a6262774554636c47b1d941d7ca44941045`.
The expanded stack with patches 0003/0004 still needs compilation and runtime
validation. It is not validated as a complete commercial HarmonyOS 7 ABI or
Tapas runtime. Neither the
presence of the interface nor the host layout test establishes a working OS.

## Exact base and input evidence

ACK commit: `ff4a6c3bb0f471a9dd186293a47b62c83829b97d` (6.18.32).
All `ack_*` inputs were downloaded from:
`https://android.googlesource.com/kernel/common/+/<commit>/<path>?format=TEXT`.
`input-sha256.json` records the original nine files used to construct the patch.

Primary common ABI source was retrieved on 2026-12-06 from
`https://gitee.com/openharmony/kernel_linux_6.6/raw/master/`:

- `drivers/accesstokenid/{access_tokenid.c,access_tokenid.h,Kconfig,Makefile}`
- `include/linux/{sched.h,uidgid.h}`
- `kernel/fork.c`
- `drivers/android/{binder.c,binder_internal.h}`
- `include/uapi/linux/android/binder.h`
- `fs/proc/base.c`

That Gitee Git endpoint requires authentication in this environment, so its
master commit ID was **not resolved**. `primary-source-sha256.json` records the
exact retrieved bytes instead of inventing a repository pin. The local `oh_*`
files retain those bytes for independent review.

Corroborating supplied port references are pinned:

- `tsryzenstech/hmos2sweet@1be080c325fee50622d4fdbd996e1dc96717feba`,
  `src/kernel/patches/0001-sweet-HarmonyOS-OpenHarmony-5.0.5-userspace-bring-up.patch`
  and `0009-binder-report-the-sender-pid-of-one-way-transactions.patch`.
- `furangelz/hmos2lemonadep@caa249573213fc145e83dd1753daf40434aa7b78`,
  `src/kernel/lemonadep/patches/0001-lemonadep-HarmonyOS-OpenHarmony-userspace-bring-up.patch`.

The implementation deliberately excludes those bring-up patches' permissive
SELinux, ignored verification, and fabricated filesystem-success paths.

## Contracts implemented

`CONFIG_ACCESS_TOKENID` adds real per-task 64-bit `token` and `ftoken` storage,
the misc node `/dev/access_token_id`, and a real permission bitmap indexed by
32-bit token. Fork/clone inherits `token` and resets `ftoken`, matching the
primary source. Exec does not separately reset the token, also matching source.
`/proc/<pid>/tokenid` and thread equivalents expose the pair with owner-read
permissions. The option is default-off and ARM64-capable via a 64BIT dependency.

Token setting retains the common source authorization: init-namespace root,
device inode owner, or UID 3081 (nwebspawn) with render bit 25 set. First-caller
token get/set requires root or membership in the device inode's supplementary
group. Permission-cache mutation requires UID 3020; root is not silently allowed.
Permission queries return the genuine stored bit as ioctl's return value;
unknown tokens return `-ENODATA`, invalid bit indices return `-EINVAL`.

The permission cache uses a mutex-protected rbtree instead of copying unsafe
legacy code. The primary 6.6 code deletes the root through a by-value root
parameter and reads node memory after dropping its lock; those bugs are absent
here. Allocation occurs outside the mutex, successful updates are real, and the
500-entry upstream bound is retained. Full ioctl numbers are checked, including
size and direction, and malformed commands return `-ENOTTY`.

`CONFIG_BINDER_SENDER_INFO` targets the C Binder implementation. The extension
initially supplied wire structs of 8, 16 and 24 bytes and ioctl allocations b/30,
b/31 and b/32. Patch 0004 corrects the canonical token/sender payloads to the
donor's 32/40 bytes, with proven reserved fields zeroed, while preserving
separate legacy selectors. Feature bits are 0 (access tokens) and 2 (sender info); no allocation
conflict exists in the pinned ACK Binder UAPI. Sender tokens are captured from
the actual caller at enqueue time and delivered to the receiving Binder thread
only after the transaction payload is copied successfully. Get ioctls copy
actual cached identity, not caller-provided identity or all-success stubs.
Existing security_binder_* hooks are untouched. Unconfigured feature fields
are zero initialized rather than exposing stack contents.

Patch 0001 follows the common synchronous sender-PID behavior. Patch 0002
separately extends the OpenHarmony sender-info ioctl to one-way calls using
ACK's existing enqueue-time `t->from_pid` snapshot. It leaves the Android
transaction payload's namespace-relative sender_pid policy unchanged. The
OpenHarmony extension returns a global TGID, as the primary interface does;
this must be considered in PID namespaces. Donor and runtime tests must decide
whether HarmonyOS 7 requires a different namespace contract.

## Integration and compile procedure

1. Start from the exact pinned ACK source. Apply these patches **after source
   extraction and before gki_defconfig**. Keep the pinned integration submodule
   pristine; use a separate reproducible work tree/overlay.
2. Run `gki_defconfig` using the baseline's exact build variables and compiler.
3. Enable `ACCESS_TOKENID=y` and `BINDER_SENDER_INFO=y` with `scripts/config`;
   require C `ANDROID_BINDER_IPC=y` and disable `ANDROID_BINDER_IPC_RUST`.
4. Run `olddefconfig`, assert the two options remain y, then compile the kernel
   and all modules normally. A focused early compile should include
   `drivers/accesstokenid/access_tokenid.o`, `drivers/android/binder.o`,
   `kernel/fork.o`, and `fs/proc/base.o`; that is not a substitute for full build.
5. Rebuild **all** Tapas/vendor modules against the resulting .config and
   Module.symvers. These patches change task_struct and Binder internal layouts;
   they make no KMI/CRC preservation claim and must not be mixed with old modules.

## Validation performed and remaining

Performed locally:

- Both patches pass `git apply --check` against the exact sparse ACK originals
  (patch 0002 checked after patch 0001).
- `uapi-layout-test.c` compiled with Clang 21, warnings treated as errors, and
  executed successfully. It asserts all 11 ioctl values and relevant offsets,
  sizes, and alignments on this ARM64 host.
- `access-token-selftest.c` compiled with the same strict warnings, **not run**.
- Verified exact ACK `include/linux/cred.h` still defines get_current_groups.
- Kernel checkpatch was not run: this host has no Perl interpreter.

The runtime self-test must be run only on a disposable patched test kernel. It
mutates the permission cache and tests real token IO, fork/reset, unprivileged
denial, UID-3020 permission updates, error cases, and Binder feature reporting.
It requires an explicit `--disposable-test-kernel` flag. Never run it on the
user's existing phone merely to validate source development.

Patch 0003 adds the actual HDF framework/OSAL/HCS source candidate; its exact
sources, licenses and port changes are described in `docs/hdf-port.md` and
`hdf-core-source-sha256.json`. Patch 0004 follows the actual donor disassembly
and pinned `communication_ipc` header, detailed in `docs/donor-ipc-abi.md` and
`ipc-wire-source-sha256.json`. An exact SPM version probe returns
`-EOPNOTSUPP`; no unsupported permission subsystem is reported as available.
Parent-HAP token registration/query and broader security semantics remain open.

Outstanding: full kernel/config-off/config-on compile, 32-bit compat user ioctl
layout on ARM64, malicious pointer/error tests, concurrent delete/query tests,
and real Binder two-process synchronous/one-way/nested/reply propagation tests.
Finally inspect the actual HarmonyOS 7 donor's libipc/token library calls,
passwd/uevent ownership, SELinux rules, token bit layout and init expectations.
The provided historical refs do not prove those commercial-7 contracts.

## KernelSU integration anchor repair

The initial native build (Actions run `47661759762`) stopped before compilation
because KernelSU edits the ends of `drivers/Kconfig` and `drivers/Makefile`.
Patch 0001 now inserts access-token integration beside the existing interior
Android Kconfig and Makefile entries. Only those two hunks changed; the native
implementation and patch 0002 are unchanged. The regression test applies the
whole series after reproducing the pinned bootstrap's exact KernelSU edits,
including validation against the SHA-256 checked sparse ACK inputs when present.
This repairs patch application; it does not establish a successful kernel build.
