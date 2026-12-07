# Disposable HDF core runtime self-test

`tests/native/hdf-selftest.c` exercises the real HDF character-device transport
from patch 0003. It is a test for the minimal framework-only HCS in that patch,
whose only driver is `HDF_KEVENT`. It supplies no replacement service, device,
event queue, fixed successful ioctl, firmware or proprietary donor executable.
Creation and compile-only validation of this test are not runtime evidence.
The test subsequently passed against the real kernel in disposable ARM64 QEMU
run `47784977543`; `provenance/native-vm-47784977543.json` and `native-vm.md`
record the exact source kernel, harness, hashes and limited scope. Queued events,
PM completion, concurrency and physical Tapas remain untested by that run.

The local candidate's 172 imported/generated files were checked against
`patches/linux-6.18/hdf-core-source-sha256.json` before deriving these assertions.
The transport contract comes from actual `hdf_io_service.h`,
`hdf_vnode_adapter.c`, `devmgr_service_start.c`, `devsvc_manager.c`,
`devmgr_service.c`, `hdf_kevent.c` and the generated minimal HCS. The donor wire
observations are separately recorded in `donor-hdf-abi.md`. Agreement with those
bounded observations does not prove the whole commercial HarmonyOS 7 HDF ABI.

## Admission and VM initialization

The test refuses to issue any ioctl unless it receives exactly
`--disposable-test-kernel`, runs as root with PID 1 as its parent, observes
AArch64 little-endian execution, and finds all of:

- A compile-time 32-character lowercase hex `HMOS_VM_NONCE` matching the
  root-owned `/hmos-vm-only` regular file, including its terminal newline.
- The exact `hmos.disposable_vm=1` kernel command-line word.
- The exact `linux,dummy-virt` compatible token in the guest device tree.

Default compilation deliberately has an invalid nonce and cannot pass admission.
These are accidental-host-execution guards for a disposable test, not a security
boundary against an adversarial privileged environment. The test has a
20-second alarm after admission and uses only immediate, zero-timeout polls.
The surrounding VM launcher must retain its own process timeout and kernel
panic detection.

`tests/native/vm-init.c` mounts guest procfs/sysfs and tmpfs `/dev`, then creates
`/dev/hdf` and the two character nodes using the numbers published by the actual
guest kernel:

| Published sysfs attribute | Required guest node |
|---|---|
| `/sys/class/hdf/dev_mgr/dev` | `/dev/hdf/dev_mgr` |
| `/sys/class/hdf/hdf_kevent/dev` | `/dev/hdf/hdf_kevent` |

`/sys/class/hdf/devsvc_mgr/dev` is also published by the selected framework; the
bounded test does not require its node or exercise its service-listener API.
Node creation belongs exclusively in the admitted guest init process. There is
no host `mknod`, mount or node-creation code in this self-test. The source uses
`alloc_chrdev_region`; the unused `HDF_MAJOR 231` macro is not a valid number to
guess. The test compares each opened character node's `st_rdev` with its sysfs
attribute and refuses symlink node endpoints.

Compile the self-test statically with the same private nonce as PID 1, using the
existing VM toolchain flags. For example, only inside the preparation process:

```sh
aarch64-linux-gnu-gcc -static -no-pie -std=c11 -Os -Wall -Wextra -Werror \
  -DHMOS_VM_NONCE='"THE_SAME_32_HEX_NONCE_AS_INIT"' \
  tests/native/hdf-selftest.c -o NEW_HDF_GUEST
```

The uppercase descriptive nonce above is intentionally invalid;
`tools/native_vm.py prepare` supplies its actual per-bundle hex nonce. The
harness validates the static AArch64 ELF, hashes its source and executable, and
includes it in the deterministic initramfs. PID 1 runs it directly after the
token/Binder child, with a 30-second outer alarm before exec. A runtime pass
requires its exact PASS line, a separate nonce-bound `HDF_CHILD_PASS` marker
after successful child exit, the token/Binder passes and orderly kernel
poweroff. Omitting the HDF executable or printing a PASS before a failed child
exit cannot satisfy host result parsing.

## Actual transport and manager checks

The C declarations assert the 40-byte, eight-byte-aligned AArch64 descriptor and
the offsets of both pointer slots, both sizes and `cmdCode`. All six ioctl
commands retain their legacy size-less numbers `0x6201` through `0x6206`.
Using a size-encoded variant of `0x6201` is checked as an invalid command.

Manager queries use ioctl `0x6201` with real dispatch commands and parse the
returned raw SBuf. There is no Binder parcel header and no guessed reply count.
Each scalar/buffer item advances by four-byte alignment; a u16 has two
meaningful bytes and two unasserted padding bytes. Strings have a u32 length
including their NUL, rounded bytes, and a zero length as the list terminator.

| Manager cmdCode | Checked real reply |
|---|---|
| 2 | Input class u32 `1`; reply `hdf_kevent` string followed by null sentinel |
| 3 | `(service string, class u16, device ID u32)` records then null sentinel |
| 4 | `(host string, host ID u32, device count u32, device records)` then null sentinel |

The source-derived expected service is `hdf_kevent`, class 1; the expected host
is `hdf_kevent_host` and device-node name is `kevent_node`. Its actual device ID
is cross-checked between the service and device queries, rather than hardcoded.
For this minimal HCS, a reply with no registered device fails. The parsers also
bound strings, records and capacities, require all reply bytes to be consumed,
and check output-buffer canaries. Additional real hardware services require an
explicit test/config update instead of being silently ignored.

## Listener and error semantics

Each of `dev_mgr` and `hdf_kevent` is opened twice to test independent per-open
state. The sequence covers initial empty state, START, repeated START, WAKEUP,
one readiness consumption per wakeup, STOP with no HUP, ignored wakeup while
stopped, restart, EXIT with HUP, repeated EXIT, close and reopen. WAKEUP marks
poll readiness but creates no event: event ioctl `0x6202` must still report
empty. The test consumes wakeups before STOP because upstream STOP does not
clear the wakeup counter. It does not assert permanent shutdown after EXIT;
upstream START can change EXITED back to LISTENING.

Assertions preserve the current source's HDF error values as Linux userspace
`errno`, even where their numeric values coincide with unrelated POSIX names:

| Condition | Expected errno |
|---|---:|
| Unknown raw ioctl or size-encoded write/read ioctl | 1 (`-HDF_FAILURE`) |
| Null write/read or event descriptor | 3 (`-HDF_ERR_INVALID_PARAM`) |
| Descriptor in a `PROT_NONE` mapping | 1 |
| Nonempty input pointing into that inaccessible mapping | 1 |
| Read/write size above `1024 * 1204` (1,232,896) | 3 |
| Manager unknown command or missing class item | 1 |
| Manager reply capacity too short or reply pointer inaccessible | 17 (`-HDF_ERR_IO`) |
| Empty event queue | 207 (`-HDF_DEV_ERR_NODATA`) |

The manager's small-output failure currently collapses the internal NORANGE
status to HDF_ERR_IO; it is not an event-resize response. Plain `read()` is
rejected with EINVAL because this vnode provides only ioctl/poll operations.
Inaccessible memory comes from a private `PROT_NONE` userspace mapping; the test
does not dereference arbitrary kernel addresses or request oversized allocation.
An empty event call must leave the descriptor and poisoned output unchanged.

The kevent probe sends the real service command 1 with an eight-byte raw u64
zero token and a poisoned output buffer. The current eight-patch tracker rejects
it with errno 3 and must leave caller buffers unchanged. The earlier four-patch
checkpoint accepted it with an empty reply; that historical success-path result
does not test the new recipient logic. The current basic probe does not exercise
a successful ACK reply; that requires a real queued and consumed event.

## Outstanding event and security coverage

The basic test does not write `/sys/power/state`, trigger suspend/resume,
load/unload drivers, write firmware, or invoke donor module/power handlers.
There is no userspace event-injection ioctl in this candidate. Consequently,
the basic PASS does not claim real queued `0xfade` events, their 24-byte object,
error 208 with required-size writeback, event retry/ordering, queue overflow,
synchronous token completion or the five-second kernel acknowledgement timeout.
The separate default-off `pm_cycle` workflow route now uses the real HDF PM
notifier as its producer in a distinct nonce-bound freezer-test guest. It
requires this basic VM to pass first against identical kernel bytes; see
`hdf-pm-test.md`. Its separately recorded real cycle passed in run
`47804503664`; preparing the route alone remains insufficient evidence. Synthetic
userspace payloads or successful zero-token acknowledgements do not close the
gap, and the basic test itself retains no power-write path.

Review also identified an internal-pointer reply hazard in the original vnode
path: service calls preseed an internal client pointer into the reply, while
the original kevent dispatch ignores that reply. This test requires the reviewed
generic-device-dispatch fix that clears the private prefix before validation or
driver callbacks. At the four-patch checkpoint, its nonzero-capacity zero-token
probe exercised the empty-success path and rejected the original pointer leak.
The eight-patch zero-token probe is an error-path canary check; its untouched
`readConsumed == 0` is not proof of a successful kernel reply. The source-level
regressions still cover reply clearing; a positive queued-ACK runtime test remains
required. No pointer bytes are printed. This regression
covers the tested kevent dispatch path, not every HDF information-disclosure or
authorization condition.

All tests remain subject to the VM's explicit permissive/no-policy boundary.
Even an actual future PASS proves neither SELinux enforcement, proprietary
donor interoperability, physical Tapas boot nor working Tapas hardware drivers.

## Local compile-only validation

The source can be checked without executing a test program or touching a device:

```sh
cc -std=c11 -Os -Wall -Wextra -Werror -c \
  tests/native/hdf-selftest.c -o NEW_HDF_OBJECT
```

Local Termux validation compiles both the default-invalid nonce and a valid
nonce definition with those strict diagnostics. The attempted native static
link cannot complete because this host lacks `crtbegin_static.o` and static
libc; that is recorded as unavailable, not as a static guest build or runtime
success. Actual Ubuntu preparation still needs the ARM64 cross compiler and
`libc6-dev-arm64-cross`, followed by static ELF checks. The ignored
`work/hdf-runtime/` holds compile logs and an explicit compile-only receipt.
