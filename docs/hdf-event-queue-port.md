# HDF vnode event-storage source layer

Integration update: the opt-in Linux series uses a checksum-identical copy as
patch 0005, followed by receipts, client-origin and kevent patches. See
`hdf-event-integration.md`. Statements below describe this layer's isolated
review and do not claim the complete new stack compiled or ran.

Prepared 2026-12-07 for the incomplete commercial HarmonyOS 7 / Tapas port.
This is a source candidate, not a claim of commercial ABI compatibility,
successful kernel compilation, kernel runtime or working physical hardware.

`patches/hdf-events/0001-vnode-owned-event-queue.patch` changes only
`drivers/hdf/framework/core/adapter/vnode/src/hdf_vnode_adapter.c`. It applies
after HDF import patch 0003 with SHA-256
`0960dd911c7511d67f36e79258b73cccb88598b49f0d609eb418e3843f01898e`, at ACK
`ff4a6c3bb0f471a9dd186293a47b62c83829b97d`. The input source SHA-256 is
`4fe9d11a3ca5e29fc09df2d7bbfb8763974e792fc1ea1082bcdbca64f60a9f47`.
The manifest records the candidate patch and output source hashes.

During isolated preparation, the active Linux series, source mirror, VM
executables/init, launch helpers, workflows and jobs were unchanged. Tests apply this patch only to a
temporary tree. No kernel, PM, VM or device path was executed during source
preparation. The previous source audit is `hdf-kevent-concurrency.md`.

## Ownership design

Both direct-client delivery and broadcast delivery now use the same owned
linked queue. The volatile cursors, array slots and cursor rollback are removed.
An event is allocated and fully cloned before publication under the metadata
mutex. Readers detach one head event and retain exclusive ownership during
user copy. A failed read can return that event to the head only if its original
listening period has not been cancelled. There is no stale slot to revisit.

Three per-client sleeping mutexes have distinct roles:

| Mutex | Work serialized | What it never covers |
|---|---|---|
| `mutex` | Queue links, counts, listener state and cancellation flags | Allocation, frees, user copies, waits for reader/producer mutex |
| `eventReadMutex` | One head reader through copy and settlement | Producer operation |
| `eventProducerMutex` | One producer reservation through clone and publication | Reader copy |

The producer mutex can cover sleeping allocation. The metadata mutex covers
only bounded metadata work; it is never held across either payload or
descriptor user copy. A reader waiting for userspace therefore cannot hold up
a producer through the queue or reader mutex. Another producer can still wait
for allocation/clone work of the preceding producer; no allocation-latency or
whole-kernel progress guarantee is implied.

## Listening periods without cursor or generation ABA

There are two independent sticky cancellation flags:

- A producer resets `eventWriteCancelled` only while reserving capacity in
  LISTENING state, under the metadata mutex. It owns the producer mutex until
  it either publishes or releases that reservation.
- A reader resets `eventReadCancelled` only while detaching its head under
  the metadata mutex. It owns the reader mutex until it requeues or frees it.

STOP and EXIT set both flags under the metadata mutex, detach all queued events
and set `eventQueueSize=0`. START changes listener state but clears neither
flag. A new operation of the same type cannot clear an old owner's cancellation
because its serialization mutex remains held by that owner. Repeated
STOP/START/EXIT cycles therefore cannot make an old read requeue or an old
producer publish in a later listening period. This avoids a wrapping numerical
epoch counter. Reader and producer flags are separate so neither operation can
reset the other's cancellation.

A successful copy already in progress may finish after STOP; its detached
event remains alive until that reader settles. A failed old-period copy still
returns its original copy/resize error, but its event is freed rather than
restored. The candidate does not wait for user copy during STOP or EXIT.

## Capacity and allocation accounting

The unified queue uses the existing linked-queue bound of 100. This replaces
the old direct-client ring's separate modulo-10 storage; capacity is an internal
policy, not a wire-field change. `eventQueueSize` counts queued events only.
`eventCount` charges every queue-owned allocation or reservation, including:

- A detached event owned by the active reader.
- The active producer reservation, before allocation and before publication.
- Queued events detached by STOP/EXIT whose outside-lock free has not finished.

The producer reserves capacity before allocating. At capacity, it can detach
the oldest **queued** event and reuse that event's charged slot; it frees the
old allocation before cloning the replacement. It cannot discard a reader's
detached event. If all charged capacity belongs to owners/retired events and
the actual queue is empty, it returns `HDF_DEV_ERR_NO_MEMORY` rather than
reading an empty list head or exceeding the bound. Failures release the
reservation after their allocation is freed. STOP resets queue size, not the
charges still held by active owners.

Cloning occurs outside the metadata mutex. The source raw-SBuf copy clones
capacity, not just written bytes. The helper checks nonzero data size,
`dataSize <= capacity` and `capacity <= MAX_RW_SIZE` (1,232,896 bytes) before
reserving. Current selected raw SBuf already limits capacity to 512 KiB; the
additional guard also rejects messages that cannot fit the transport's maximum
read size. These are kernel-producer admission checks, not new userspace
ioctls or a different event serialization. The bound is per client, not a
global memory budget across arbitrary open files. The source's potentially
large per-event capacity remains a deployment policy consideration.

The oldest-event drop policy is retained. A failed replacement allocation can
therefore leave the oldest event dropped, as in the original send path. This
storage patch does not falsely acknowledge a dropped synchronous kevent.

## Wire and listener behavior retained

`EventDataProcess()` and `HdfSbufCopyToUser()` remain byte-identical to the
input. In particular:

| Condition | Existing HDF result exposed as Linux errno |
|---|---:|
| Empty event stream | 207, descriptor untouched |
| Short event buffer | 208, required `readSize` written back; payload untouched |
| Payload user-copy failure | 17, no descriptor copy |
| Descriptor user-copy failure | 17, even if payload copy already occurred |
| Null descriptor or read size above `MAX_RW_SIZE` | 3 |
| Descriptor copy from userspace fails | 1 |

Same-period failures retain the same head before later events; retry has the
same event ID and SBuf bytes. A listener-period change intentionally invalidates
that pending retry. No ioctl numbers, 40-byte descriptor layout, 24-byte
HdfSysEvent object, SBuf alignment or acknowledgement payload is modified.

The legacy direct-send helper still returns success when a client is not
LISTENING; this patch does not interpret that as actual acceptance. Existing
wakeup-counter behavior is retained. STOP clears event storage; EXIT clears it
and reports HUP. Repeated START remains idempotent. Final client destruction
stops/drains, detaches adapter membership, then waits for existing producer and
reader owners before destroying their mutexes and freeing the client.

## Callers, lock order and remaining boundaries

The selected direct-client producers are kevent fanout in `hdf_kevent.c` and
service-status delivery in `servstat_listener_holder.c`. Kevent already holds
its module/client-list mutexes; service-status delivery already holds its
service-manager mutex. Current allocation paths already sleep. No IRQ-safe
producer contract is established by the old `NoLock` name. The remaining
`HdfVNodeAdapterSendDevEventNoLock()` name means the caller supplies client
lifetime protection; the shared queue helper now takes its own locks.

Lock order is:

- Broadcast: adapter → producer → metadata.
- Direct send: existing caller lifetime lock → producer → metadata.
- Read: reader → metadata.
- STOP/EXIT: metadata, then outside-lock frees.
- Destructor: stop/drain; adapter membership removal; release those locks;
  wait for producer and reader owners.

No producer takes the reader mutex. No metadata critical section acquires the
producer or reader mutex. Final VFS release excludes new file operations;
existing selected producer locks protect client traversal. This patch does
not add references to raw client pointers or repair concurrent adapter/cdev
service removal. That broader lifetime design remains separate.

Kevent still counts opens rather than delivered/listening recipients, accepts
duplicate acknowledgements, and uses allocation-address tokens. A later
coordinated receipt API may expose accepted/consumed/cancelled delivery without
callbacks into kevent locks; it is not silently simulated here. Until separately
repaired, those acknowledgement problems remain even when storage is sound.

## Host validation and unverified gates

Run:

```sh
python3 -B -m unittest discover -s tests -p 'test_hdf_event_queue.py' -v
```

Fourteen tests pass locally. They verify patch input/output hashes, apply it in
a temporary tree, compile the exact candidate queue/lifecycle/read functions
and actual descriptor/list declarations with strict C11 diagnostics, and run
them under explicit host pthread fixtures. Deterministic condition-variable
gates pause source operations at clone, payload copy, descriptor copy and free
boundaries. Tests cover publication, failed/successful reads through repeated
STOP/EXIT/START, serialized retry order, both send paths, 100-event overflow,
reader-owned capacity, retired-full capacity, short-buffer writeback, both copy
failures, allocation/clone/mutex-init failures, unread close and accounting.
Fixtures assert that allocation, free and user copy never run under the
metadata mutex and that live event allocations do not exceed 100.

Pthread mutexes, allocator/SBuf/user-copy fixtures and deterministic scheduling
do not establish Linux memory-model, kernel object-lifetime, fault-handling,
KASAN/KCSAN/lockdep or PM runtime correctness. Actual kernel compile, reviewed
guest concurrency tests and product/device validation remain unverified gates.
