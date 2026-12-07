# Reviewed HDF event integration on Linux 6.18

The opt-in native series now has eight patches. Patches 0001–0004 are unchanged
from the kernel and scoped QEMU checkpoint in runs `47777240874` and
`47784977543`. The full eight-patch series compiled in run `47799487292`,
including all 77 HDF C units. Basic and a separate real queued-event/ACK/freezer
VM cycle passed in run `47804503664`; both exact bundles and actual consoles
were independently rechecked. The old four-patch receipt still cannot admit
this series. See `provenance/native-kernel-47799487292.json` and
`provenance/native-vm-47804503664.json` for the exact evidence and scope.

| Active patch | Reviewed source reference | Purpose |
| --- | --- | --- |
| 0005-hdf-vnode-owned-event-queue.patch | hdf-events/0001 | One owned queue, bounded allocation accounting, serialized readers/producers and STOP/EXIT cancellation |
| 0006-hdf-tracked-event-delivery.patch | hdf-events/0002 | Reference-counted acceptance/consumption/cancellation receipts with independent listener epochs |
| 0007-hdf-client-transport-origin.patch | hdf-events/0003 | Constructor-owned client type; reject unsupported kernel/unknown clients before vnode casts |
| 0008-hdf-kevent-recipient-delivery.patch | hdf-kevent/0001 | Accepted recipient identities, once-only consumed ACKs, checked IDs and honest PM veto/unwind |

All paths in the active column are under `patches/linux-6.18/`. Their bytes are
identical to the review references under `patches/`. The series records all
eight checksums. `hdf-events-integration.json` records the copy map and complete
174-file final HDF tree, including 170 unchanged files from the base import.
The original import patch and its 173-file provenance remain unchanged.

The per-layer manifests retain `inactive` and `active_series_modified=false`
from isolated source preparation. These are historical review snapshots. They
do not override the current `series.json` selection. Tests still apply those
layers separately in temporary trees; the integration test verifies the active
copies, order and all final file bytes together.

## Reviewed corrections and limits

The kevent review found two additional errors before activation. POST_SUSPEND
must not return a notifier stop mask on a local cleanup failure, since that
would skip later callbacks during resume or robust-chain rollback. It now
attempts both resume operations, logs errors and returns non-stopping
`NOTIFY_OK`. PREPARE retains its real veto and explicit own-partial-work unwind.
Tests use the actual pinned ACK notifier-chain implementations for this rule.

Both vnode and kernel-created clients previously reached the same service
Open callback, although event fanout required a vnode client. The new
framework-owned transport field is initialized in both actual constructors;
kevent rejects unsupported origin before enrollment, and direct-send APIs
reject it before `container_of`. No private-pointer or surrounding-memory
heuristic supplies client type.

**Kernel source ABI changes:** `HdfDeviceIoClient` grows from 16 to 24 bytes on
AArch64. Existing member offsets stay unchanged, but all kernel HDF consumers
must be rebuilt against this header. Reusing old binaries is unsupported.
The 40-byte ioctl descriptor, raw SBuf alignment, 24-byte event object and
eight-byte ACK payload stay unchanged. Invalid/zero/duplicate/nonrecipient
ACKs now report actual errors instead of silently succeeding.

The basic guest test now expects errno 3 for a zero ACK and checks untouched
buffers. That rejected request cannot exercise a successful empty reply. A
real queued/consumed ACK is required to test that success path. The separate
PM guest exercised it successfully in run `47804503664`; no new fake-success
command was introduced to make the basic test pass. The generic reply-clearing
and event-copy functions remain byte-identical to the earlier tested source.

Queue/receipt tests, full kevent tests and nine constructor/origin cases compile
actual source functions and headers under explicitly limited host fixtures.
They do not establish Linux scheduler/memory-model behavior, KASAN/KCSAN or
lockdep results. Broad adapter/cdev removal and device-object lifetime remain
unresolved; the live-client/service-lifetime preconditions still apply.

The compiled current series and its basic/one-cycle PM runtime now have
separate evidence. The manifests' false compile/runtime flags remain frozen
source-preparation snapshots. New source changes require a fresh matching build
and runtime; overflow/cancellation, multiple recipients, timeout veto, real
kernel concurrency instrumentation and hardware adapters remain unverified.
The basic harness remains separate from the
new default-off `pm_cycle` workflow route; `hdf-pm-test.md` describes its own
real-producer freezer guest and actual-basic-pass admission. Preparing that
route does not establish a queued-event or PM runtime result. No phone write,
donor execution, working hardware claim or complete HarmonyOS 7 ABI claim follows from this source integration.
