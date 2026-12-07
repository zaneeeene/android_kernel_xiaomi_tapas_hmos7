# HDF kevent recipient and delivery source layer

This source layer was reviewed against the exact HDF mirror on 2026-12-07.
The opt-in Linux series now applies its checksum-identical copy as patch 0008,
after the three vnode layers; see `hdf-event-integration.md`. The expanded
stack has not compiled as a kernel and has no VM, physical-device, commercial
HarmonyOS 7 boot or runtime result. Per-layer manifests retain preparation-stage
review flags; the active integration record identifies current selection.

The baseline and source hashes are pinned in
`patches/hdf-kevent/source-manifest.json`. The single changed source is
`drivers/hdf/khdf/manager/src/hdf_kevent.c`; its baseline SHA-256 is
`db519272399f291d9235276ccbe1dd47800afa2bb67aac1bc13d9fc072bb649b`.
The source corresponds to the existing [concurrency audit](hdf-kevent-concurrency.md),
with ACK `ff4a6c3bb0f471a9dd186293a47b62c83829b97d` and HDF reference
`e14801f662a84540349248d843e7143dbb927b40`.

The candidate depends on the **separate inactive vnode patches** under
`patches/hdf-events/`: first the owned event queue, then tracked delivery
receipts, then the constructor-owned client transport discriminator. It must
not be applied alone to the old ring sender or paired with a fabricated
receipt implementation. The shared declaration is the real
`inner_api/host/shared/hdf_event_delivery.h` introduced by that prerequisite.
The manifest pins all three prerequisite patches and the resulting vnode,
receipt-header and client-header hashes. Review application order is:

1. `patches/hdf-events/0001-vnode-owned-event-queue.patch`
2. `patches/hdf-events/0002-tracked-event-delivery.patch`
3. `patches/hdf-events/0003-client-transport-origin.patch`
4. `patches/hdf-kevent/0001-kevent-recipient-delivery.patch`

## Internal delivery contract and unchanged wire

`HdfDeviceSendEventToClientTracked(client, id, sbuf, &receipt)` returns:

- `HDF_SUCCESS` and one retained, non-NULL receipt for an accepted event;
- `HDF_DEV_ERR_NODATA` (`-207`) and NULL for a non-listening client or an
  event cancelled before publication;
- an actual error and NULL for a failed delivery.

The opaque receipt reports `QUEUED`, `CONSUMED`, or `CANCELLED` through
`HdfEventDeliveryQuery()`. STOP, EXIT and final close cancel the old listen
epoch, including **consumed events that have not yet been acknowledged**.
Overflow cancels that exact receipt; its terminal cancellation reason is
preserved even if the epoch is subsequently stopped. Query remains valid
after the queue event and vnode client are freed. `HdfEventDeliveryPut(NULL)`
is a no-op; each non-NULL sender reference is released exactly once.

The kevent source does not add a callback into vnode or kevent locks. It
polls receipt cancellation in completion slices of at most **20 ms** before
the existing five-second total completion deadline. Scheduler delays, lock
contention and allocation latency can extend wall-clock latency; this is a
polling interval, not a real-time cancellation guarantee.

The existing public event APIs remain in place. The event object is still
the same 24-byte `struct HdfSysEvent`, null-content raw SBuf event is still
32 bytes, and ACK command 1 still receives **one raw eight-byte u64** without
a buffer-length wrapper or Binder prefix. Malformed, zero, expired,
nonrecipient, queued-only and duplicate acknowledgements return an actual
error. The repair preserves the full **64-bit eventClass**, removing the
old internal `uint16_t` narrowing. Asynchronous events retain token zero.

## Membership, IDs and failure accounting

Before module lookup, reference acquisition or allocation, service Open requires
`client->transport == HDF_DEVICE_IO_CLIENT_TRANSPORT_VNODE`. The third
prerequisite appends the framework-owned `HdfDeviceIoClientTransport` field and
sets it in both actual constructors before Open. KERNEL, UNKNOWN and other
origins return `HDF_ERR_NOT_SUPPORT`, retain their driver-private field, and
are never enrolled for vnode event delivery. Device pointers and `priv` are
not used as type guesses. This is explicit unsupported kernel-client event
transport, not an implemented kernel event listener.

Each accepted vnode Open creates one retained `HdfKeventClient` identity.
Duplicated/fork-inherited descriptors share that open description; they do
not get extra obligations. The origin field preserves existing AArch64 device
and private-pointer offsets 0/8, but grows the kernel C struct from 16 to 24
bytes. All kernel HDF consumers must be rebuilt against the changed source
header. It changes no userspace ioctl, SBuf or event-object wire layout.
Every synchronous wait has its own recipient list. A node is added only after the tracked enqueue actually accepts an
event. The wait records accepted and outstanding counts separately, rather
than snapshotting all service opens or treating ignored enqueue as delivery.

Each node retains its per-open identity and receipt. An ACK must match both
the opaque wait ID and that identity, and Query must report `CONSUMED`.
Settling the node once prevents duplicate decrement and underflow. An
identity retained by a wait cannot be freed/reused for a newly opened client.
Zero accepted recipients complete without the five-second wait when no
delivery/allocation error occurred. This is not a policy requiring a
userspace listener to be present; adding such a product policy is separate.

Synchronous tokens come from a global nonzero monotonically increasing
u64 counter, protected by its own mutex. `UINT64_MAX` is the last valid ID;
the next request fails with `HDF_ERR_OUT_OF_RANGE`, never wraps to zero or
reuses a historical token. Failed attempts may consume IDs. Neither service
Release nor a later Bind/Init resets the sequence. **This kernel-lifetime
claim depends on the actual `DRIVERS_HDF` boolean Kconfig and built-in
`hdf_core-y` linkage.** It does not authorize converting HDF to an unloadable
Linux module without adding a separately persistent ID allocator.

A wait remains explicitly open for recipient additions until fanout ends.
Even an already settled first recipient cannot complete the wait while
another recipient may still be added. The first observed allocation, delivery,
cancellation or timeout error is preserved; a later successful enqueue or
ACK does not replace it. A failed handshake is aborted after fanout is
sealed. Any already queued event token then becomes expired when the sender
removes its wait, and cannot accidentally acknowledge a later wait. Known
STOP/EXIT/CLOSE cancellation maps to `HDF_ERR_BAD_FD`, and exact overflow maps
to `HDF_ERR_QUEUE_FULL`; an unspecified cancellation maps to `HDF_ERR_IO`.
Close queries outstanding receipts before applying its own cancellation, so
an already terminal overflow is not replaced by a later close error. No
cross-subsystem timestamp ordering is inferred from polling snapshots.

The candidate limits one service instance to **256 open descriptions** and
**64 pending synchronous waits**, returning `HDF_ERR_DEVICE_BUSY` on
admission beyond those limits. Sender-owned recipient receipt references
are therefore bounded by 16,384 plus a temporary enqueue reference. Vnode
queue/event ownership has its own bounds in the prerequisite patch. All
allocation and SBuf-write failures unwind the wait, SBuf, recipient and
reference ownership that was actually acquired.

## Locks and module storage lifetime

A single kevent metadata mutex serializes membership, fanout, recipient
settlement, ACK and wait-list removal. It replaces the old two-mutex lock
ordering problem. The global module-publication mutex may precede that
metadata mutex during release; the dedicated ID mutex is acquired from
fanout and never acquires either outer mutex. There is no inverse
module-publication acquisition from a kevent metadata section.

Tracked enqueue takes the vnode producer/short metadata locks, and Query
takes only the receipt's independent short epoch lock. It must not take the
vnode read/user-copy lock or call back into kevent. The vnode cleanup path
must not invoke service Release while holding a queue lock that tracked
enqueue needs. The supplied prerequisite follows that separation. Completion
waiting happens with **no kevent metadata lock held**. Thus a slow userspace
copy does not hold a mutex needed by kevent fanout or receipt polling.

`HdfSysEventSend()` obtains a real Linux `kref` under the global publication
mutex before using `g_keventModule`. Each open identity also retains the
module; recipient nodes retain their identity until sender cleanup. Service
Release unpublishes the global pointer, clears `device->priv`, marks the
module stopping and wakes waits, then unregisters PM/FB notifiers and drops
the registration/owner reference. Direct senders and surviving open
descriptions keep the module and its mutex allocated until their actual
last reference. Close/Dispatch use the retained per-open module, so they do
not need to fetch the cleared `device->priv`.

This repairs the kevent object's own storage lifetime under those paths.
It does **not** establish safe broad HDF service removal. The existing
`HdfVNodeAdapter`/`OsalCdev` unregister-versus-open/ioctl/poll/release lifetime,
device-object/framework lifetime, and fully concurrent Bind/Init/Release
protocol remain outside this single-file patch. A valid live vnode-open
description is still the tracked-enqueue precondition. Kernel-created
`HdfIoServiceAdapterObtain()` clients are identified by their real constructor
and rejected by kevent Open; the send-to-client entry points also check that
identity before any vnode container conversion. This does not establish
lifetime safety for an adapter already freed by unsupported removal.

## Linux PREPARE veto and unwind

The old notifier logged a failed `SendKevent()` and unconditionally invoked
`PowerStateChange(SUSPEND)`. The candidate checks the required handshake
first. On failure it **does not invoke the suspend transition** and returns
`notifier_from_errno()` with Linux `-ETIMEDOUT`, `-ENOMEM`, `-EBUSY`, or
`-EIO`, rather than returning an arbitrary HDF status as a notifier result.

The inspected ACK's `suspend_prepare()` calls
`pm_notifier_call_chain_robust(PM_SUSPEND_PREPARE, PM_POST_SUSPEND)`.
`notifier_call_chain_robust()` rolls back only the callbacks before the
failing callback (`nr - 1`); it will not unwind this callback's own partial
work. Accordingly the candidate sends a best-effort asynchronous RESUME
event after a failed userspace prepare. If `PowerStateChange(SUSPEND)` was
actually entered and failed after part of its host iteration, it first
calls the existing RESUME transition, then sends userspace RESUME. The
original failure remains the returned veto even if cleanup also fails.

This is an attempted unwind through the available manager API, not proof
that every driver's partial transition is reversible. A closed or stopped
client cannot be forced to receive the unwind event, and the existing
manager exposes no per-host transaction ledger. Those limits are explicit;
the repair never converts them into successful ACKs or proceeds with the
kernel suspend anyway. POST_SUSPEND always attempts both userspace and
kernel resume and logs their exact local error values, then returns the
**non-stopping `NOTIFY_OK` status**. It cannot veto resume: returning
`notifier_from_errno()` here would set `STOP_MASK` and skip later cleanup
callbacks, including callbacks visited during robust-chain rollback. The
PREPARE path retains its real veto. The optional FB blank notifier uses the
same handshake-before-transition and partial-unwind rules for display-off;
display-on errors are logged and also return `NOTIFY_OK` to preserve the
remaining cleanup callbacks.
The exact inspected ACK power/notifier source digests and immutable source
URLs are recorded in the kevent manifest's `notifier_reference` list.

## Validation and remaining gates

`tests/test_hdf_kevent_delivery.py` extracts the exact base source from the
active import patch, verifies before/after/patch hashes, applies the
three prerequisite patches and the inactive kevent patch in a fresh temporary
tree, verifies the resulting vnode/header/source hashes, and compiles the **entire patched
`hdf_kevent.c`** with
`-Wall -Wextra -Werror -Wmisleading-indentation -pthread`. It uses the real HDF
list/status/event-object headers and the actual tracked-delivery declaration
header from the separate inactive prerequisite, plus the actual transport enum
and client struct extracted from the third prerequisite's device descriptor.
Fixture listening/error controls live in separate side tables rather than
invented fields in that struct. Linux primitives, receipt
state transitions, SBuf operations and manager calls are clearly marked
host fixtures. No host fixture is shipped as a kernel implementation.

The **22 passing cases** cover exact object/raw ACK shape and high event
class bits; explicit transport rejection before allocation/ref/enrollment and
unchanged private data; accepted membership; queued, duplicate, shared-description,
nonrecipient and expired ACKs; sealed fanout; zero recipients; consumed
STOP/EXIT/drop cancellation and actual close settlement; multiple pending
waits; two concurrent direct senders; first-error preservation; allocation
and serialization failures with allocation accounting; ID exhaustion across
service rebind; admission limits; notifier veto/unwind; a direct-send thread
racing service Release; and actual five-second host-fixture timeout cleanup.
Four of those regressions compile the exact unchanged
`notifier_call_chain()` and `notifier_call_chain_robust()` bodies from the
pinned ACK, retained as the hash-checked host-only
`patches/hdf-kevent/host-notifier-chain.c` excerpt. For both userspace-resume
delivery failure and kernel-resume failure, they verify that a following
POST callback runs in the normal chain and in `nr - 1` robust rollback. The
returned PREPARE veto is preserved and the local resume diagnostics are
observed. A fifth case checks the analogous optional display-on behavior.
The excerpt supplies no kernel implementation; tracing and RCU access remain
explicit host fixtures.

Host C fixture conditionals and loop bodies are braced to avoid GCC
`-Wmisleading-indentation` pitfalls. The available local `gcc` is a Clang 21
alias; the successful compile is not reported as a genuine GCC execution.

Receipt transitions in these kevent tests are fixtures. Their actual vnode
epoch/queue implementation has separate source tests in the prerequisite;
the kevent fixture tests alone do not establish real STOP/overflow/close
delivery behavior. POSIX mutex/refcount/completion fixtures do not model the
Linux scheduler or memory model. Kernel compile/modpost, KASAN/KCSAN,
lockdep, reviewed-kernel concurrency tests, cancellation latency and PM
behavior remain outstanding. No device, VM or physical suspend operation
was run for this candidate.
