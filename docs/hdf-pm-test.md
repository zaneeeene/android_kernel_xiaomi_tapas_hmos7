# Opt-in disposable HDF PM freezer test

`tools/native_pm_vm.py` and `tests/native/hdf-pm-init.c` provide a separate,
nonce-bound QEMU guest for `tests/native/hdf-pm-selftest.c`. The native VM
workflow's `pm_cycle` input defaults to **false**. The basic native VM's guest,
archive, protocol, result and lack of a power-write path are unchanged.

Selecting `pm_cycle=true` permits PM preparation only after the actual basic VM
has passed. The PM guest uses the identical admitted Image, final configuration
and current native-stack receipt, with its own initramfs, nonce, process,
console and result. It does not execute commercial donor programs or access a
phone. The initial host implementation tests were not runtime proof. A later
actual run `47804503664` passed this real cycle on the exact compiled eight-patch
kernel; the retained result is described below.

## Prerequisites and proof identity

The existing workflow first verifies the successful same-repository source run,
its source commit, exact artifact selection, every artifact checksum, native
stack and exported UAPI. The basic native VM then runs normally. The PM tool
independently rechecks its `prepare.json`, all exact basic archive members,
static guest executables, current reviewed guest sources and native stack.
It verifies the basic `result.json` and bounded console's SHA-256/size, nonce,
zero process status, no timeout/log limit and narrow proof boundary, then calls
`native_vm.analyze_result()` on that actual console again. A boolean PASS field
or a printed child line alone cannot admit the PM guest.

Current basic bundle admission also independently verifies the selected PDR
manifest, both source-only provider receipts and full C/header snapshots. The
PM gate rechecks that exact basic proof and matching result field; it cannot
omit provider evidence or promote those receipts to compilation/runtime proof.
The recorded no-PDR eight-patch checkpoint below remains historical and is
refused under the new common-provider manifest identity.

Image, config and stack-receipt bytes must match that basic bundle exactly.
Preparation records the basic receipt and console hashes, and the PM run
revalidates them before launching QEMU. PM source programs, executables,
initramfs and kernel/config/stack hashes are independently checked again.
These are local integrity and consistency checks; they do not authenticate
external build causality or a firmware vendor signature. Workflow API/source
admission remains the enclosing provenance boundary.

The actual selected config must contain exactly one enabled assignment for
each built-in option: `SUSPEND`, `SUSPEND_FREEZER`, `FREEZER`, `PM`, `PM_SLEEP`,
`PM_DEBUG` and `PM_SLEEP_DEBUG`. `PM_AUTOSLEEP` and `PM_TEST_SUSPEND` must each
be explicitly disabled. Missing, modular, conflicting or duplicate settings
fail closed; the tool never changes the kernel configuration. The prior
four-patch build's archived config has the needed settings, but its stack and
runtime evidence cannot stand in for the new eight-patch candidate.

## Why this uses a real producer without device suspend

This control-flow proof uses ACK commit
`ff4a6c3bb0f471a9dd186293a47b62c83829b97d` from `sources.lock.json`:

- [kernel/power/main.c](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/kernel/power/main.c)
- [kernel/power/suspend.c](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/kernel/power/suspend.c)
- [kernel/power/process.c](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/kernel/power/process.c)
- [kernel/power/power.h](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/kernel/power/power.h)

`pm_test_store()` selects `TEST_FREEZER` under the system-sleep lock. The
`freeze` state write enters `PM_SUSPEND_TO_IDLE`. `suspend_prepare()` calls the
robust `PM_SUSPEND_PREPARE` notifier chain **before freezing processes**. HDF's
real notifier therefore queues its synchronous suspend event while the listener
can run and acknowledge it. No event-injection ioctl or mock producer is added.

The writing task is excluded from the subsequent freezing of userspace and
freezable kernel tasks. After successful preparation, `enter_state()` takes
`if (suspend_test(TEST_FREEZER)) goto Finish;` before
`suspend_devices_and_enter()`. It does not enter device-suspend callbacks,
`suspend_enter()`, the s2idle loop, CPU offlining or platform sleep. `Finish`
calls `suspend_finish()`, which thaws processes/filesystems and calls
`PM_POST_SUSPEND`; HDF sends its actual asynchronous resume event.

Userspace really can be frozen briefly. Guest alarms are therefore not an
independent hang watchdog. The host launcher supplies a separate 180-second
default QEMU timeout, accepts only 90–600 seconds, bounds retained console
output, and kills/reaps only its own QEMU process group on timeout. The guest
has no network, disks, other programs, second HDF client or other PM writer.
This source proof must be reviewed again after changes to ACK power sources,
HDF notifiers, guest programs or configuration.

## Guest admission before power writes

The dedicated PID 1 validates AArch64 little-endian root execution, a fresh
32-character lowercase hexadecimal compile-time nonce, and its root-owned,
single-link, non-group/world-writable 33-byte regular marker. After mounting
proc, it requires exactly one of each matching boot argument:

- `hmos.disposable_vm=1`
- `hmos.hdf_pm_test=<same PM nonce>`
- `suspend.pm_test_delay=0`

Duplicates and conflicting values are rejected. The complete NUL-delimited
device-tree compatible list must contain exactly the token `linux,dummy-virt`;
substring matches do not admit another machine. This is accidental-execution
protection within an owned guest, not an adversarial root security boundary.

PID 1 mounts guest proc/sysfs/tmpfs and verifies SELinux `enforce=0` without
loading a policy. It creates only the console/null and the HDF event device;
the HDF device number comes from `/sys/class/hdf/hdf_kevent/dev`. It starts
one test child with `--disposable-pm-freezer-test` and remains passive. No
Binder, token or manager test is run concurrently in this PM VM.

The PM child repeats its own nonce, boot-argument, marker, architecture and
parent-PID-1 admission. Read-only checks require actual `pm_test_delay=0`,
`freeze_filesystems=0`, `pm_freeze_timeout=20000`, and a published freeze state.
Held writable endpoints must be real root-owned regular sysfs attributes,
opened `O_NOFOLLOW`. The character node must match its published HDF identity.
The only power writes select `pm_test=freezer`, write `freeze\n` once to the
state attribute in a child, and restore the previous `pm_test` selection.

## Queued event, consumed receipt and successful ACK

The final selected stack is described in `hdf-event-integration.md` and
`patches/linux-6.18/hdf-events-integration.json`. Its event producer uses
`HdfDeviceSendEventToClientTracked()`, accepted recipient identities and the
owned vnode queue. The old ring/CAS and unconditional unknown-token success
behavior do not describe this eight-patch source.

The ioctl descriptor remains 40 bytes with eight-byte alignment, write pointer
offset 8, read-size offset 16, read pointer offset 24 and command offset 32.
Commands remain size-less `0x6201` write/read, `0x6202` event read, `0x6203`
START and `0x6204` STOP. The actual system event's 24-byte object is:

| Object offset | Field | Size |
|---:|---|---:|
| 0 | power class, value 1 | 8 |
| 8 | opaque synchronous token; zero for resume | 8 |
| 16 | event ID: suspend 0, resume 2 | 4 |
| 20 | reserved zero | 4 |

The full raw SBuf is **32 bytes**: u32 object length 24; the event object at
byte offset 4; then u32 null-string length 0 at offset 28. Parsing copies the
unaligned object; it does not cast or interpret the token as an address.

The existing real guest test checks this one-cycle sequence:

1. Open/START one HDF listener and require empty-event errno 207 with unchanged
   descriptor and poisoned output. Fork the state writer, which immediately
   closes the inherited HDF description; it creates no second service open.
2. On real `POLLIN`, request the suspend event with capacity 1. Require errno
   **208**, required `read_size=32`, every other descriptor byte unchanged, and
   intact output/canaries. The current owned-queue reader retains the same head
   on this failure within the unchanged listener epoch; no ring rollback or
   concurrent-reader guarantee is assumed.
3. Require readiness and retry exactly 32 bytes. Check command `0xfade`,
   `read_consumed=32`, the suspend object, nonzero opaque token, zero reserved,
   null content, output tail and canaries. Require empty queue before ACK.
4. Send command 1 through `0x6201` with exactly one raw eight-byte token u64.
   Successful vnode read has already marked the tracked receipt CONSUMED.
   `CompleteKevent()` requires this same accepted open and a live unsettled
   consumed receipt. Zero, still-queued, duplicate/unknown and nonrecipient
   tokens cannot claim success. The guest sends exactly one valid ACK and
   checks empty successful reply (`read_consumed=0`) with untouched poison.
5. Receive the actual async resume object with ID 2/token 0 and do not ACK it.
   Reap an exit-0 state writer whose write returned all seven bytes. Require
   the whole cycle in **under 4000 ms**, before the real five-second ACK
   deadline, then require empty queue, restore/read back the saved mode,
   STOP/close and exit successfully.

The guest's finite deadline is conservative on slow emulation; a late result
is a failure. An unsuccessful state write or prepare/freezer error cannot pass
merely because unwind generated a resume event. A successful ACK tests the
real private-reply-prefix clearing path that the new basic invalid-zero-ACK
case cannot reach.

## Supervision, result and cleanup

The PM child has a 40-second flag-setting alarm and its state-writing child a
30-second alarm. Failure kills only that known child and permits at most 25
seconds to reap it. A successfully reaped writer allows restoration/readback
of `pm_test`. If it cannot be reaped, restoring a mode while a transition may
hold the sleep lock is unsafe, so the guest fails without attempting that
restore. No userspace signal promises to interrupt uninterruptible kernel work.

The separate host parser requires, once each and in order: nonce-bound PM init
START, the exact C test PASS, PID 1's `PM_CHILD_PASS` after child exit 0, nonce
init PASS, its POWEROFF, and later kernel `reboot: Power down`. Unexpected PM
protocol records, wrong nonce, basic-only PASS, failure diagnostics, panic,
Oops, BUG, invalid console encoding, nonzero exit, timeout or log limit reject
the run. QEMU exit 0 or the C PASS line alone never suffices.

PM evidence is retained separately in `pm-bundle/`, `pm-run/`, `pm-prepare.log`
and `pm-run.log`; the basic `bundle/` and `run/` records remain intact. Both
successful and failed evidence are uploaded by the existing always-run step.
A successful result sets only the real one-cycle queued-event, consumed-receipt
ACK and freezer/notification completion claims. Device/platform suspend,
multiple recipients, races, timeout-veto/error unwinds, full ABI, SELinux
enforcement, drivers, donor execution and physical Tapas remain unverified.

## Use and local checks

After the exact current native candidate compiles, opt in through the existing
workflow's **Run workflow** form with its successful source run ID and
`pm_cycle=true`. The basic pass remains a mandatory predecessor. A missing PM
config option fails at preparation rather than silently changing the candidate.

For an already admitted local candidate and a real successful basic bundle:

```sh
python3 tools/native_pm_vm.py prepare \
  --kernel /absolute/candidate/Image --config /absolute/candidate/.config \
  --stack-receipt /absolute/candidate/.hmos-native-stack.json \
  --basic-bundle /absolute/evidence/bundle --basic-run /absolute/evidence/run \
  --output /absolute/evidence/pm-bundle --disposable-pm-freezer-test
python3 tools/native_pm_vm.py run \
  --bundle /absolute/evidence/pm-bundle \
  --basic-bundle /absolute/evidence/bundle --basic-run /absolute/evidence/run \
  --output /absolute/evidence/pm-run --timeout 180 --disposable-pm-freezer-test
```

These commands run only in the explicitly owned disposable-QEMU workflow;
output directories must be absent. The local tool does not perform the
workflow's GitHub API admission on unrelated files supplied manually.

```sh
python3 -B -m unittest discover -s tests -p 'test_native_pm_vm.py' -v
python3 -B -m unittest discover -s tests -p 'test_hdf_pm.py' -v
```

The host tests cover real init C compilation/refusal, pure parsers, prerequisite
receipt/console and archive tampering, missing config, cross-kernel refusal,
process supervision/timeout precedence and workflow opt-in ordering. Mock ELF
and console fixtures are explicit host test inputs, never kernel/runtime proof.
The original six PM parser/serialization/guard tests remain separate. Earlier
inactive-source preparation is recorded under ignored `work/hdf-pm-test/`;
its old four-patch whole-file hashes are historical, not current admission.

## Verified one-cycle runtime checkpoint

Run `47804503664` at harness `b3f46df` executed the opt-in PM steps after its
actual basic VM pass, using source kernel `47799487292` and unchanged stack
`17153677f732ec248977327189f61eb2a8b1b80646091a1756123273ddf1993f`.
The real PM guest passed in 1.504 seconds with QEMU exit zero, no host timeout
or log limit. Its retained console shows actual freezing/thawing, HDF PREPARE
and resume, the C one-cycle PASS, zero child exit, nonce-bound PID 1 completion
and subsequent kernel powerdown. Both basic and PM bundles and both actual
consoles were independently revalidated after download.

PM console SHA-256:
`b9a5c184b0a3a0ddb4126e4a223c007cb28c88b0bd976a557891276da001c93e`.
`provenance/native-vm-47804503664.json` records source/Image/config identity,
prepared bundle hashes, the separate basic prerequisite and both outcomes.
Only the exact one-cycle scope above is established. None of the separately
listed timeout-veto, concurrency, physical suspend or hardware requirements
is closed by this result.
