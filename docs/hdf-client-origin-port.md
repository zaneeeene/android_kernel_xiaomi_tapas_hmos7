# HDF client transport-origin source layer

Prepared 2026-12-07 for the incomplete commercial HarmonyOS 7 / Tapas port.
The opt-in Linux series now uses a checksum-identical copy as patch 0007;
`hdf-event-integration.md` records the complete order and source readback.
This layer has no kernel compile, guest runtime, phone or commercial ABI result.

Apply `patches/hdf-events/0003-client-transport-origin.patch` only after the
separate owned-queue 0001 and tracked-receipt 0002. `origin-manifest.json`
pins the exact prerequisites, descriptor/vnode input and output hashes,
host harness and imported-source inventory. Existing 0001/0002 are unchanged.
The coordinated kevent candidate must also reject unsupported origin before
enrolling a client; the vnode API's precondition alone cannot establish that.

## Actual construction paths and repaired boundary

The original `HdfDeviceIoClient` held only `device` and driver-owned `priv`.
Both the vnode-file constructor and `HdfIoServiceAdapterObtain()`'s kernel
constructor called the same service `Open` callback with that structure.
Kevent's original `Open` accepted both. Later fanout passed either client to
the vnode-only send routine, whose `container_of` assumed a different enclosing
object for the kernel-created client. Neither non-NULL `device` nor `priv`
distinguishes the objects; documenting a vnode-only precondition did not make
kevent's own enrollment obey it.

The candidate appends a framework-owned `transport` enum to the client:

| Value | Meaning | Constructor |
| --- | --- | --- |
| 0 | UNKNOWN; not admitted as a vnode transport | Zero/default/unidentified client |
| 1 | VNODE | `HdfNewVNodeAdapterClient()` |
| 2 | KERNEL | `HdfHdfIoServiceKClientInstance()` |

Both constructors assign their origin **before** invoking service `Open`.
They retain `device` and driver-owned `priv`; no surrounding-memory, pointer
alignment, service-name or private-data heuristic determines transport.
Drivers must not modify this framework field. It is a type/transport contract,
not a security boundary against arbitrary code executing inside the kernel.

`HdfDeviceSendEventToClient()` and the tracked variant return
`HDF_ERR_NOT_SUPPORT` for every non-VNODE origin before attempting a vnode
`container_of`. Invalid NULL client/device parameters keep their existing
parameter error. The tracked API clears the caller's output receipt to NULL
before either rejection. VNODE origin still requires the caller to own a valid
live client lifetime; the field does not supply missing object references or
make a freed client safe to inspect.

The coordinated kevent `Open` rejects UNKNOWN/KERNEL/other values before its
module lookup, reference acquisition, allocation, list insertion or `priv`
mutation. A normal kernel obtain of `hdf_kevent` therefore fails through the
real existing Open-failure cleanup instead of enrolling an invalid event
recipient. Generic kernel service clients remain usable for services whose
Open/Dispatch contract supports them; this patch does not claim a vnode event
transport for those objects.

## Source ABI cost

This is an explicit **kernel HDF source ABI change**. On the AArch64 layout,
`device` remains at byte 0 and `priv` at byte 8; `transport` is appended at
byte 16. Structure size grows from 16 to 24 bytes. All kernel HDF consumers,
embedded client containers and external modules built against the old header
must be rebuilt together. Retaining old member offsets does not make old
binary consumers compatible: an old standalone allocation is too short for
the new field.

The 40-byte `HdfWriteReadBuf`, 24-byte `HdfSysEvent`, raw u64 ACK, SBuf format
and ioctl numbers are unchanged. No client structure is copied into those
userspace wire payloads. External binary/kernel consumers have not been
inventoried by scanning this selected source import.

`client-origin-source-audit.json` records the imported-file scan and every
client-name occurrence. Within the 173 selected HDF files, only two concrete
storage declarations exist, both in `hdf_vnode_adapter.c`: the vnode wrapper's
`ioServiceClient` and kernel wrapper's `client`. Both enclosing allocation
paths were inspected and updated. No client typedef alias, direct standalone
`sizeof(struct HdfDeviceIoClient)` allocation or positional client aggregate
was found in that imported scope. Pointer parameters and stored references in
kevent/service-status listeners were reviewed separately. This is a bounded
source inventory, not proof about unselected drivers or proprietary modules.

## Validation boundary

`tests/test_hdf_client_origin.py` starts from the exact active import, applies
0001, 0002 and 0003 in an explicitly anchored private temporary repository,
then verifies descriptor/vnode output hashes and unchanged imported files.
It compiles the **complete actual patched descriptor/service headers**, actual
client-container declarations and exact constructor, Open/Close, recycle and
direct-send entry-point functions. Compile-time checks cover the appended
source layout and unchanged wire sizes. Standard C declarations and explicit
host fixtures supply Linux file/wait objects, allocation, mutexes and private
queue operations. The queue and receipt implementations have their separate
27 source tests; this fixture does not replace them with a runtime claim.

Nine focused tests pass. Callback checks prove origin and untouched initial
driver-private data at actual Open entry. Tests cover normal kernel recycle,
vnode close, kernel/vnode Open rejection, both wrapper allocation failures,
all three vnode mutex-init failures, exact unsupported-origin errors before
private queue invocation, NULL tracked results and bounded source inventory.
Open failure releases precisely the enclosing allocation and acquired native
structures; it does not invoke Release for an Open that failed. Existing
unrelated vnode errno behavior is not redesigned.

An independent exact-application readback under `work/hdf-client-origin/`
contains 174 HDF files after the receipt header is added; all 171 base files
outside this candidate's two changed files remain byte-identical. Linux
kernel compilation, full-source consumer rebuild, real concurrency/lockdep,
native runtime, commercial interoperability and device tests remain required.
