# HDF kevent acknowledgement and event-lifetime source audit

Source-only review, 2026-12-07. The reviewed patch is
`patches/linux-6.18/0003-hdf-core-6.18.patch`, SHA-256
`b3a159ffc3c3dabad9788bcb3e84da93b89035b5a9acc038da7a058467206941`, based on
ACK `ff4a6c3bb0f471a9dd186293a47b62c83829b97d`. HDF source reference:
`openharmony/drivers_hdf_core` commit
`e14801f662a84540349248d843e7143dbb927b40`.

This review identifies source-level failure sequences and repair requirements.
No PM trigger, HDF device ioctl, kernel concurrency test, VM, physical device
operation or exploit was executed. A host harness exercises two extracted
functions with explicit single-thread fixtures; it is not kernel runtime or
memory-model evidence. No patch or test integration is changed by this audit.

All line references below refer to complete **added source files inside this
exact patch**, not line numbers in the patch text. Abbreviations:

| Label | Added source path | SHA-256 |
|---|---|---|
| K | `drivers/hdf/khdf/manager/src/hdf_kevent.c` | `db519272399f291d9235276ccbe1dd47800afa2bb67aac1bc13d9fc072bb649b` |
| V | `drivers/hdf/framework/core/adapter/vnode/src/hdf_vnode_adapter.c` | `4fe9d11a3ca5e29fc09df2d7bbfb8763974e792fc1ea1082bcdbca64f60a9f47` |
| C | `drivers/hdf/khdf/osal/src/osal_cdev.c` | See ignored `work/hdf-kevent-review/sources.json` |
| M | `drivers/hdf/khdf/osal/src/osal_mutex.c` | See the same manifest |

## The actual path and existing protection

K:332–355 adds one `HdfKeventClient` and increments `clientCount` on each
**service open**, before any START-listening ioctl. Separate opens count
separately. A duplicated or fork-inherited file description does not invoke a
second service open; its final release is the relevant close. V:652–675 calls
the service Open callback. V:705–715 calls its Release callback before freeing
the vnode client.

K:145–161 takes the module wait mutex, then `clientMutex`, snapshots
`clientCount` into `waitCount`, and sends to every open client. Contrary to an
earlier attribution, kevent does **not** use the mutex-backed linked
`eventQueue`: K:156 calls `HdfDeviceSendEventToClient()`, V:819–831 calls
`HdfVNodeAdapterSendDevEventNoLock()`, and V:509–516 selects the ring sender at
V:458–483 unconditionally. There is no interrupt-context test selecting it.
The regular broadcast `HdfDeviceSendEvent()` uses the separate linked queue
through V:486–505 and V:801–816.

The module mutex serializes kevent fanout producers until each fanout ends; it
is released while a synchronous sender waits for completion. Consequently more
than one wait can be pending. It does not serialize producers against ring
readers. `clientMutex` protects membership and is held through fanout.
K:373–378 removes/frees a closing kevent client under that same mutex. Therefore
**an ordinary kevent close-versus-fanout client use-after-free is not established**
by these paths: fanout's client traversal is protected.

K:302–311 holds the wait mutex while finding/decrementing a wait. Sender
timeout/removal/free at K:170–172 uses the same mutex. The u64 token is compared
to list members; it is not dereferenced. An unmatched expired token does not,
by itself, establish a wait-object use-after-free.

M:63–72 confirms these are sleeping Linux mutexes. The current ToClient path is
not an established IRQ-safe interface: current producers already use sleeping
mutexes and allocations. Any actual IRQ requirement needs a separately reviewed
atomic enqueue/deferred-work contract, not an assumption that “NoLock” means
safe in every context.

## Confirmed acknowledgement-accounting failures

### An open that does not listen forces an unsatisfiable wait

K:150–156 counts all service opens. V:462–464 silently returns success without
enqueuing when that client's status is not LISTENING. START/STOP/EXIT at
V:522–554 never update the kevent recipient count.

Concrete sequence: open A and B; START only A; produce one synchronous event.
The sender initializes `waitCount=2`; only A gets the event. A reads it and
acknowledges once, leaving count 1. B cannot learn this event's token through
its event stream, so the otherwise healthy operation reaches the five-second
timeout. Closing B after fanout has the same accounting consequence: close
decrements `clientCount`, but does not settle B's obligation in existing waits.

There is a second exact zero-recipient race: sender observes the unlocked
positive count at K:136, the last client closes before sender obtains
`clientMutex`, and the sender then creates a wait with `waitCount=0` and no
recipients. Nothing completes that wait; it also waits five seconds. Allocation
or enqueue failure similarly leaves an undeliverable obligation. The fanout
loop also overwrites `ret` for each client instead of preserving earlier
delivery errors; this is especially relevant for asynchronous sends.

### One client can satisfy another client's obligation

`HdfKeventIoServiceDispatch()` receives the actual `HdfDeviceIoClient`, but
K:325–326 passes only module and token to `CompleteKevent()`. The wait has only
one aggregate u32 count, with no recipient identities or acknowledged set.

Concrete sequence: A and B both listen; one event sets count 2 and gives each
the same token T. A acknowledges T twice before B acknowledges. K:305 changes
2 → 1 → 0 and K:307 completes the wait. B has not completed its work. A client
opened after fanout is likewise not excluded from acknowledging T if it
possesses that token. The missing check is membership in this event's captured
recipient set, not a userspace PID check.

A further acknowledgement while the completed wait remains listed changes
0 → `UINT32_MAX`. Saturating the count would prevent this underflow but would
**not** prevent A from consuming B's obligation. Returning ioctl success is
not proof of valid acknowledgement: K:329 returns 0 even for unmatched tokens.

### Pointer reuse aliases a later wait

K:111 exposes `(uint64_t)eventWait` in the event object. K:304 uses address
equality as event identity; K:172 eventually frees that allocation. A retained
old event/token can therefore match a later wait **if the allocator reuses the
same address**. This is a conditional but exact aliasing failure: expire T,
create a different wait at T, deliver an old acknowledgement, and the new
wait's count is decremented. The local host harness deliberately reuses storage
to establish this equality behavior; it does not establish allocator reuse
frequency in a real kernel. The token also discloses an allocation address to
its permitted recipients. No arbitrary pointer dereference is needed or claimed.

The present PM notifier logs a `SendKevent()` failure and still returns
`KernalSpacePmNotify()` at K:244–249. A timeout is therefore not itself a PM
veto in this implementation. Repair must explicitly decide whether a failed
recipient cancels/vetoes the operation or remains an advisory failure, using
correct notifier return conventions rather than returning arbitrary HDF errors.

## Confirmed ring publication and lifetime failures

### A cursor is published before its slot, even with one producer and reader

V:449–451 advances `writeCursor` before V:453 stores the event pointer. The
`writeHeadEvent` flag is only raised when the ring was initially empty
(V:446–448). This sequentially consistent interleaving needs no speculative
CPU reordering:

1. Begin with `R=0, W=1`, slot 0 containing A.
2. Producer reserves slot 1, making `W=2`, then pauses before storing B.
3. Reader consumes/frees A, making `R=1`.
4. Another read sees `R!=W`, reads slot 1 and CAS-advances `R=2` at V:295–297.
5. An initially NULL slot returns NODATA at V:299–301. Producer then stores B
   and wakes readers, but `R=W=2`: B has been skipped and its allocation leaks.

After wraparound, consumed slots still contain their freed pointers: V:312
frees the event without clearing its slot. The same schedule on a reused slot
can pass a stale pointer into `EventDataProcess()` and free it again. The barrier
at V:454, placed **after** the slot store, cannot repair earlier publication.
Adding only a barrier or READ_ONCE/WRITE_ONCE is insufficient.

### Modulo cursor rollback has an independent ABA failure

V:279–312 claims an event before copying it, then on copy/resize failure tries
to restore its cursor using only modulo-10 values. With two readers sharing a
single open description:

1. Slow reader claims E0 from slot 0, advancing `R:0→1`, then pauses during an
   error-producing copy/short-buffer path before rollback.
2. Another reader and serialized producer process E1 through E10. Both cursors
   return to 1, and slot 0 now holds a stale pointer to already freed E10.
3. The slow reader's rollback CAS “expected 1, restore 0” succeeds through ABA.
4. E0 is retained without an owning queue slot, and `R=0, W=1` makes the stale
   slot 0 readable again.

This proof remains after fixing publication order. A generation/ownership
design or serialized reads is required. The inactive one-reader PM candidate
has no second reader doing these cursor transitions; its short-read rollback
and exact errno 208/`readSize=32` assertions remain source-correct in that
bounded sequence. That is not general concurrency coverage.

### STOP, EXIT and close omit ring disposal

The cleanup helper V:529–537, STOP/EXIT V:539–554 and destructor V:631–649 drain
only the linked list, not the ring. START → receive an asynchronous ring event
→ close without reading therefore leaks that event and SBuf. STOP leaves ring
events available to `READ_DEV_EVENT`; EXIT reports HUP but its direct event
ioctl still lacks a status gate. Restart can expose an older synchronous token.
These are ordinary lifecycle sequences, not a required race.

### The linked queue also needs a cleanup-counter repair

Do not simply move sends into the existing linked queue and consider the work
complete. `HdfVnodeCleanEventQueue()` frees all entries without resetting
`eventQueueSize`. Fill that queue to its 100-entry bound, STOP, START, then send
one event: V:394–395 sees the stale count and calls the drop helper V:371–381
on an empty list. The helper treats the list head as an event container.
Reset the count under the queue lock and preserve/check the nonempty invariant
before dropping a head.

## Fix direction that retains the raw-u64 ABI

The event object, ioctl numbers and acknowledgement payload need no wire-layout
change. The reference userspace `FinishEvent()` forwards `syncToken` with
`HdfSbufWriteUint64()`; it does not require the token to be a kernel address.
Implement and review these invariants as a coherent internal change:

1. **One defined transport and lifetime.** Consolidate process-context ToClient
   delivery onto one per-client event queue, or replace the ring with a proven
   ownership design supporting the actual reader/producer count. Fix cleanup
   counts and drain all event storage exactly once on STOP, EXIT and final
   close. Do not preserve stale events across a listener generation boundary.
2. **Copy ownership outside the producer lock.** Serialize reads with a separate
   read lock; pin or detach the selected event under a short metadata lock,
   release that metadata lock for user copy, then finish or safely reinsert
   only if the listener generation still permits it. Current linked-queue read
   V:323–337 holds the client mutex across user copy. Merely routing fanout
   there can stall PM fanout before its five-second completion wait even starts.
   Define cancellation and resize/copy-error ownership explicitly.
3. **Real recipient accounting.** Atomically determine whether delivery was
   accepted by a listening client; do not use open count or a success value
   that also means “silently ignored.” Capture stable per-open recipient
   identities for each wait, including generation/refcount protection. Count
   one obligation per accepted description, not per descriptor or process.
4. **Exactly one acknowledgement per captured recipient.** Pass `client` into
   the completion routine. Consume an entry once under the wait lock; reject
   or harmlessly ignore repeats, nonrecipient clients and expired IDs without
   decrement. Avoid using an unpinned reusable client pointer as sole identity.
5. **Opaque nonrepeating event IDs.** Replace allocation-address tokens with
   nonzero u64 IDs whose reuse policy covers pending waits, delayed event
   copies, module lifetime and wraparound. A checked monotonic sequence with
   explicit exhaustion/lifetime handling is sufficient to remove address ABA;
   keep the legitimate raw-u64 serializer unchanged.
6. **Explicit failure/cancellation.** On close, STOP, overflow, allocation or
   delivery failure, settle the affected obligation with a real cancellation
   result and wake the sender as appropriate. Do not pretend that the recipient
   acknowledged successfully. Preserve an earlier fanout error. Skip/complete
   a genuinely zero-recipient wait without its five-second timeout.

Preserve lock ordering. Current fanout takes module wait mutex → client-list
mutex. A close hook must not hold `clientMutex` then acquire the wait mutex,
which would invert that order. Similarly, a STOP callback holding a vnode queue
mutex must not acquire an outer kevent lock while fanout waits for that queue
mutex. Capture stable references and perform cancellation through a reviewed
consistent lock order; do not solve membership by introducing a lock cycle.

## Teardown boundaries and tests still needed

The ordinary close protection above does not establish safe service removal.
V:787–798 unregisters/frees adapter and cdev without retaining open clients;
C:175–196 dereferences the inode cdev in later poll/ioctl/release wrappers, and
C:244–258 unregisters then directly frees the cdev allocation. K:383–404 frees
the module without draining `clientList` or obtaining references for direct
`HdfSysEventSend()` callers. PM notifier unregistration does wait for its
blocking-notifier callbacks at the pinned ACK, but it does not cover arbitrary
direct callers that fetched `g_keventModule` at K:182. Source interleavings
therefore require a separate remove-versus-open/direct-send lifetime design.
Do not attribute those conditional removal failures to an ordinary close.
The minimal HCS's preloaded kevent is also not automatically a dynamically
unloadable service: `DevmgrServiceUnloadDevice()` rejects non-dynamic/preloaded
devices. Reachability and removal policy must be tested separately.

Required deterministic regression cases before claiming these issues fixed:

- A listening/B merely open; zero listeners; last close between count check
  and snapshot; close/STOP/EXIT before acknowledgement; send allocation failure.
- Two recipients with duplicate A acknowledgements; a client opened after
  fanout; zero, expired and deliberately reused historical IDs; shared
  descriptions; two simultaneous pending waits. B must retain its obligation.
- Producer paused between cursor reservation and publication, with both NULL
  and reused slots; the ten-step failed-read rollback schedule. These should
  become impossible under the replacement queue's ownership invariants.
- Unread asynchronous close with allocation accounting; STOP/EXIT/restart
  disposal; fill 100 → STOP → START → send; exact short-buffer required-size
  and retry behavior, failed user copies, and concurrent read/send/stop.
- Bounded fanout while another reader's user copy is delayed; separate
  remove-versus-open/ioctl/direct-send tests if removal is supported.
- Actual reviewed-kernel KASAN/KCSAN/lockdep and guest lifecycle validation
  after host/source checks. No physical runtime claim follows from either.

Ignored `work/hdf-kevent-review/` contains exact extracted source hashes and
`ack-source-harness.c`. That harness compiles the unchanged `CompleteKevent()`
and `HdfKeventIoServiceDispatch()` with a no-op single-thread mutex, a simple
u64 SBuf fixture, and counted completion callback. Its five passing behavior cases
establish duplicate counting, absent membership checks, underflow, controlled
address-reuse aliasing, and unmatched-token success for those functions. They
do not reproduce kernel scheduling, allocator behavior, actual completions,
ring races or PM execution. Source interleavings above supply the ring proof;
the deterministic kernel tests remain outstanding.
