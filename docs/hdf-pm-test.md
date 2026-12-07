# Inactive disposable HDF PM-event guest candidate

Prepared 2026-12-07. `tests/native/hdf-pm-selftest.c` is a separate, **inactive**
candidate for a dedicated disposable QEMU ARM64 VM. It is not included in
`tools/native_vm.py`, `tests/native/vm-init.c`, an initramfs, a workflow or a live
job. The existing basic HDF test intentionally has no power-write path. Do not
activate this candidate until the basic native compile/runtime test has passed
and this separate PM test has received a dedicated guest-init/launcher review.

Local C compilation, parser/serialization tests and admission refusal do not
establish kernel runtime. No PM trigger, suspend, HDF completion, phone operation
or QEMU execution was performed while preparing this candidate. There is no
HarmonyOS 7 boot, commercial ABI, donor interoperability or Tapas driver claim.

## Why the pinned freezer path does not enter system sleep

The proof uses the actual ACK commit
`ff4a6c3bb0f471a9dd186293a47b62c83829b97d` from `sources.lock.json`, not a
general assumption about Linux `pm_test` behavior. Primary source files are
available at these immutable locations:

- [kernel/power/main.c](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/kernel/power/main.c)
- [kernel/power/suspend.c](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/kernel/power/suspend.c)
- [kernel/power/process.c](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/kernel/power/process.c)
- [kernel/power/power.h](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/kernel/power/power.h)

The relevant control flow is:

1. `main.c:pm_test_store()` selects `TEST_FREEZER` under `lock_system_sleep()`.
   `pm_test_show()` puts brackets around the selected value. The candidate saves
   the previous mode, writes `freezer\n`, reads the selection back, and checks it
   again in the writer child immediately before its state write.
2. `main.c:state_store()` decodes the literal `freeze` label and calls
   `pm_suspend(PM_SUSPEND_TO_IDLE)`. `suspend.c:enter_state()` explicitly permits
   `TEST_FREEZER` for this state; only the core/processors test levels are
   rejected for suspend-to-idle.
3. `suspend_prepare()` calls the robust `PM_SUSPEND_PREPARE` notifier chain
   **before** freezing processes. The real HDF notifier therefore queues its
   synchronous event while the listener process can still read and acknowledge
   it. This is not an injected event or a fake service.
4. `power.h:suspend_freeze_processes()` freezes userspace and then freezable
   kernel threads. `process.c` excludes the current state-writing task from
   freezing and thaws tasks on the documented failure paths. The listener and
   PID 1 may themselves be frozen temporarily, so guest userspace timers are
   not an independent watchdog during this interval.
5. After successful preparation, `enter_state()` executes
   `if (suspend_test(TEST_FREEZER)) goto Finish;` **before** its call to
   `suspend_devices_and_enter()`. That branch prevents device-suspend callbacks,
   `suspend_enter()`, the `s2idle_loop()`, CPU offlining and platform sleep entry.
6. `Finish` calls `suspend_finish()`, which thaws processes and filesystems and
   calls `PM_POST_SUSPEND`. The real HDF notifier queues its asynchronous resume
   event. A preparation/freezer failure is a test failure even if its unwind
   also emits a resume event: the child's state write must return all 7 bytes.

This proof assumes the reviewed, pinned kernel and a single purpose guest with
no other PM sysfs writer. The userspace readback and state write are not an
atomic transaction against another privileged writer. The dedicated init must
remain passive and no other HDF client may be open during the cycle. Recheck
this proof after changing the ACK base, PM sources, HDF sources or guest setup.
The guards protect against accidental execution; they are not an adversarial
privileged-environment security boundary.

## Admission before power writes

All environment admission checks must pass before selecting a test level or
issuing a state write:

- Exactly one argument: `--disposable-pm-freezer-test`.
- Real/effective UID 0, a PID greater than 1, and parent PID exactly 1.
- AArch64 little-endian execution.
- A compile-time `HMOS_VM_NONCE` of exactly 32 lowercase hexadecimal characters.
  The default `compile-only-unconfigured` deliberately fails.
- A root-owned, non-group/world-writable, single-link regular `/hmos-vm-only`
  file of exactly 33 bytes, holding the same nonce and a final newline.
- Exactly one occurrence of each required command-line word:
  `hmos.disposable_vm=1`, `hmos.hdf_pm_test=<the same nonce>`, and
  `suspend.pm_test_delay=0`. Conflicting or duplicate values are refused.
- A complete NUL-delimited device-tree compatible list containing the exact
  token `linux,dummy-virt`.

Read-only prerequisites then require the actual
`/sys/module/suspend/parameters/pm_test_delay` value `0\n`,
`/sys/power/freeze_filesystems` value `0\n`, the default
`/sys/power/pm_freeze_timeout` value `20000\n`, and a published freeze state.
The test does not change these attributes. The zero delay must already have
been supplied when booting the future dedicated guest. Both writable endpoints
are opened with `O_NOFOLLOW`, checked as root-owned regular sysfs attributes,
and held open before use. The HDF character node must match the device number
published at `/sys/class/hdf/hdf_kevent/dev`; no device numbers are guessed and
this program performs no mounts or `mknod`.

The only power writes are `pm_test=freezer`, exactly one child write of
`freeze\n` to `/sys/power/state`, and restoration of the previously selected
`pm_test` mode. There is no poweroff, reboot, driver load/unload, firmware write,
host power operation, event injection, address probe, race stress or repeated
token acknowledgement. The token is opaque and never printed or dereferenced.

## Actual event and acknowledgement contract

The C descriptor preserves `tests/native/hdf-selftest.c`: 40 bytes, eight-byte
alignment, pointer offsets 8 and 24, read-size offset 16, command offset 32, and
the legacy size-less ioctl values `0x6201` through `0x6204` used here.

`hdf_kevent.c:KeventPmNotifierFn()` maps `PM_SUSPEND_PREPARE` to power-event ID
0 with a synchronous completion token and `PM_POST_SUSPEND` to power-event ID
2 without a token. `PrepareEvent()` zero-initializes a `struct HdfSysEvent` and
writes a buffer followed by a NULL content string using the actual raw SBuf.
`osal_sysevent.h` defines the event object as:

| Object offset | Field | Size |
|---:|---|---:|
| 0 | power event class, value 1 | 8 |
| 8 | opaque synchronous token, or zero for resume | 8 |
| 16 | event ID, suspend 0 or resume 2 | 4 |
| 20 | reserved, initialized zero | 4 |

The 24-byte object is not the entire ioctl output. The exact **32-byte** SBuf
is a four-byte buffer length `24`, the 24-byte object, then a four-byte null
string length `0`. There is no Binder header, extra eight-byte alignment or
userspace pointer interpretation. Parsing copies the object from byte offset
4 rather than casting an unaligned pointer.

The candidate opens one `hdf_kevent` file and STARTs its listener. The actual
kevent producer uses `HdfDeviceSendEventToClient()`, which unconditionally
selects the per-client ring via `HdfVNodeAdapterSendDevEventNoLock()`; it does
not use the separate mutex-backed linked `eventQueue`, even for PM callbacks.
Here “queued” describes a pending event, not that separate linked-list path.
The candidate checks an empty event stream first, then forks one child to
perform the real state write. The parent performs this bounded sequence:

1. Wait for real `POLLIN`; request the queued suspend event with capacity 1.
2. Require ioctl failure with **errno 208**, descriptor `read_size=32`, and
   every other descriptor/output byte unchanged. The exact source is
   `HDF_DEV_ERR_START=-200` plus `HDF_DEV_ERR_NUM(-8)=-208`, returned directly
   by `EventDataProcess()` through the vnode ioctl. It is not a guessed POSIX
   error name. `ReadDeviceEventInRingBuffer()` first advances `readCursor` with
   a CAS, calls `EventDataProcess()`, then on this error CAS-restores that cursor
   if no other reader has changed it. This candidate has exactly one reader:
   the child closes the inherited HDF description and never reads it. Its
   short read therefore retains the pending ring event for retry. This is not
   a guarantee for concurrent readers or ring wraparound.
3. Require persistent readiness; retry with exactly 32 bytes; require command
   `0xfade`, `read_consumed=32`, the expected suspend object, nonzero token,
   null content, intact canaries and untouched output tail. Require immediate
   queue emptiness after consuming that event, before acknowledging it.
4. Send command 1 using ioctl `0x6201` with the received token serialized as
   exactly one raw eight-byte u64. The actual `CompleteKevent()` reads that u64,
   finds the pending wait object by equality, decrements its count and completes
   at zero. The token receives exactly one acknowledgement. A success return
   alone is insufficient because this service also returns success for a
   nonexistent token; the rest of the PM cycle and time bound are mandatory.
5. Receive the actual queued asynchronous resume event with ID 2, class 1,
   zero token, zero reserved and null content. Do not acknowledge it.
6. Reap a successfully exited child, require its state write result to equal 7,
   and require the full cycle to finish in **under 4000 milliseconds** measured
   from before the fork. With the verified zero PM test delay, the source's
   `wait_for_completion_timeout(..., 5 * HZ)` cannot account for a passing
   cycle. This is deliberately conservative on a slow VM: a timing failure is
   not promoted to success.
7. Require no remaining readiness and empty-event errno **207** with unchanged
   descriptor/output. This checks no duplicate remains after this one cycle;
   it does not test or claim token deduplication, replay protection, queue
   overflow, multiple clients, listener races or completion lifetime races.

The cursor rollback above preserves the candidate's exact errno/descriptor
assertions for its one-reader sequence; no C or parser-test change is implied
by correcting the transport attribution. The ring's publication and lifetime
properties still require separate review; this inactive candidate does not
certify them. See `hdf-kevent-concurrency.md` for the bounded source audit.

The acknowledgement also requires `read_consumed=0` and an untouched nonzero
reply buffer. It depends on the reviewed private-reply-prefix fix already
required by the basic test. It does not probe alternative tokens or commands.

## Cleanup and limits

The parent uses a 40-second alarm with a flag-only signal handler, a two-second
initial-event poll and a four-second success deadline. The state-writing child
has its own 30-second default-action alarm. The parent uses nonblocking wait
and bounded polls; on failure it sends SIGKILL only to its known child and
allows at most another 25 seconds for reaping. The child closes its inherited
HDF description immediately, so fork does not add a second service open or an
extra acknowledgement obligation.

After the writer is reaped, success and ordinary failure paths restore and
read back the saved `pm_test` mode, stop listening and close their descriptors.
A restoration/readback failure prevents PASS. If the child cannot be reaped,
the candidate explicitly fails and reports that restoring `pm_test` while a
state write may hold the transition mutex would be unsafe. It does not attempt
that potentially blocking restore. No userspace alarm guarantees interruption
of arbitrary uninterruptible kernel work or operation while userspace is
frozen. A future launcher therefore needs an independent host QEMU timeout
(at least 70 seconds), panic/hang detection, and disposable VM teardown.
This candidate itself never powers off either guest or host.

There is currently no dedicated launcher or result parser. A future activation
must require both successful test exit and a nonce-bound PID 1 completion
record; printing the C PASS line alone is not evidence. It must reject kernel
panics, Oopses, HDF send timeouts, unsuccessful state writes, missing restoration
and killed/stuck children. Do not reinterpret a basic VM PASS as a PM test PASS.

## Pinned inputs and local verification

The inspected repository baseline was `7e6079b`. Patch 0003 at inspection had
SHA-256 `bd8ffc2f48de6f4ddcfceebd6295cb83b547cb360c50b34ce12d7a21b2077e8c`.
HDF is pinned to OpenHarmony `drivers_hdf_core`
`e14801f662a84540349248d843e7143dbb927b40`; this is a source reference, not a
claim of commercial HarmonyOS equivalence. Exact source mirrors inspected here
are under ignored `work/hdf-linux-compile/exact-ack-application/drivers/hdf/`.
Recompare relevant functions against any subsequent patch revision before
activation; these hashes intentionally identify the source actually read.

The finalized concurrent patch revision was also compared against the inspected
baseline: SHA-256
`b3a159ffc3c3dabad9788bcb3e84da93b89035b5a9acc038da7a058467206941`.
The only added-file source delta is a kernel-only `fallthrough;` annotation
between the existing unlaunch call and common initialized-node cleanup in
`HdfDeviceNodeDestruct()`. The PM event producer, acknowledgement handler,
vnode queue/read/resize/poll functions and their whole-file hashes below remain
unchanged. The annotation adds no branch or cleanup operation and is absent
after nonkernel preprocessing. This comparison is source review, not a kernel
build or runtime result.

| Source relative path | SHA-256 |
|---|---|
| ACK `kernel/power/main.c` | `b5c5657565ace404102283c7e3d24c0cd1881278656250b22e1ffb86a5b40159` |
| ACK `kernel/power/suspend.c` | `e2919c74d9420569e1b7df4416670d4310c96acbc640e3a65c0020dbb552e513` |
| ACK `kernel/power/process.c` | `99fd2e68350da5d68d6ac487ef8b63e947d8f7afcc826924654f5cbcd04ca3ef` |
| ACK `kernel/power/power.h` | `5c97d8fe98fc10461ff690c84acc530c427b68e0e4c93229f9226515c9e02506` |
| HDF `khdf/manager/src/hdf_kevent.c` | `db519272399f291d9235276ccbe1dd47800afa2bb67aac1bc13d9fc072bb649b` |
| HDF `framework/core/adapter/vnode/src/hdf_vnode_adapter.c` | `4fe9d11a3ca5e29fc09df2d7bbfb8763974e792fc1ea1082bcdbca64f60a9f47` |
| HDF `framework/utils/src/hdf_sbuf_impl_raw.c` | `a91e458d898dff23fc7d3a0bc4edae0c8067b7d2cd517f847cbe4fa68a444e0f` |
| HDF `inner_api/utils/osal_sysevent.h` | `bd4b8bb810bdacb28faac6db47bf47167b62505a1daa97f952fee90a29964fe6` |
| HDF `inner_api/utils/hdf_base.h` | `60af9215e4e27c52f5315e334b5a82b91ee02e129cebc31c0ad2296a87b594b7` |
| HDF `inner_api/core/hdf_io_service.h` | `61700caa81181b05ecbd84ad7110753cb870dc1f419ddf42bd3d4991ed30d1cf` |

Ignored `work/hdf-pm-test/ack/sources.json` records downloaded ACK source URLs
and hashes. The inspected archived configuration
`local/builds/47763735455/build/k618/out-gki/.config` has SHA-256
`52c3763e1174f5398aeedd6ff97fa38910422b067a175f9ae6fd6f15fcc03bde` and enables
`SUSPEND`, `SUSPEND_FREEZER`, `PM_DEBUG`, `PM_SLEEP_DEBUG` and built-in PL011.
It disables `PM_AUTOSLEEP` and `PM_TEST_SUSPEND`. A future PM launcher must
validate the actual kernel's configuration and source/stack receipts rather
than treating that older archived configuration as its runtime identity.

The host test command is:

```sh
python3 -B -m unittest discover -s tests -p 'test_hdf_pm.py' -v
```

Its six tests compile the actual candidate using strict C11 diagnostics and
exercise only pure parsers, a synthetic little-endian byte vector, raw-u64
serialization and intentional early admission failures. They neither replace
kernel/HDF functions with stubs nor call the guest power path. Local Termux
compilation with invalid and valid nonces passes `-Os -Wall -Wextra -Werror`.
Static guest linking and actual QEMU kernel runtime remain separate unverified
gates; this host lacks the static libc startup object/library needed for the
normal static guest link. No source-only or host-parser result closes them.
