# Donor HDF transport observations

## Scope and identity

Static follow-up for the verified Mate 60 `BRA-AL00` HarmonyOS 7 donor
`BRA-LGRP1-CHN 207.0.0.111(SP10)`, examined on 2026-12-06. Package SHA-256:
`cc9602470e03cfae71302ff2c785c62fa63a0cc6e69ab5d323003f85288bfc69`.
The integrity boundary and image extraction are recorded in `donor-abi.md`.
No donor executable/library was run, no filesystem image was mounted, and no
phone was read or modified for this investigation. Host tools read local image
and ELF bytes only. OEM signature trust and target runtime remain unverified.

These findings corroborate selected commercial userspace wire expectations
against reference source. They do **not** certify the whole HDF ABI, boot,
security policy, hardware support, or a Linux 6.18 integration build.

Three regular files were extracted with the locally built `dump.erofs --cat`
from system image directory `/system/lib64/chipset-sdk-sp/`:

| File | Bytes | SHA-256 |
|---|---:|---|
| `libhdf_utils.z.so` | 118048 | `f2d6ef3c5330b87326c7f096bd9c0fcc23930e6f000785ad3fa2d56301335119` |
| `libhdf_ipc_adapter.z.so` | 110392 | `400c3be17eaf4b4d55a1243de4b5854b379e298ef22c5eb8dd9060a252ee162b` |
| `libhdf_host.z.so` | 73952 | `5fdfe8e485e90e51c1f0c4b74dd6841a4b627f88b062ed6038be4625cedf432a` |

The actual syscall transport implementation is in **`libhdf_utils.z.so`**.
The IPC adapter is a separate library; its filename is insufficient to locate
the kernel device transport. The already extracted `hdf_devmgr` executable
has SHA-256 `0c7f2670b1789bb9041ad9980fadff2df29b9208ea28e58c70750717a42fa8bc`.

ELF headers, dynamic symbols, strings, LLVM AArch64 disassembly and XZ-decoded
`.gnu_debugdata` supplied the following observations. Mini-debug data supplies
local function identities, not source code. LLVM's original disassembly may
label instructions with the nearest *exported* function; use the explicit VAs
and mini-debug symbol table for the local function boundaries below. All VAs
in this report refer to the corresponding ELF, before its runtime load bias.

The REA skill's read-only export inspection independently identifies the
utils ELF as AArch64, 64-bit little-endian, with 213 defined dynamic exports.
Its complete export evidence is
`ev_113e6f30ce7f4ef832dbad245d6f04fa2f18974472ce62dfefa3d07fe81c3827`.
This corroborates identity and symbol inventory, not the behavior of an export.
No REA native engine or target runtime was opened.

## Device pathname selection

`HdfIoServiceAdapterObtain`, utils VA `0xb688`, supports both layouts:

1. At `0xb6c0`–`0xb6d0`, it calls `access("/dev/hdf/", F_OK)`.
2. At `0xb724`–`0xb744`, it selects `/dev/hdf/` when that access succeeds,
   otherwise `/dev/`, and formats `%s%s` with the requested service name.
3. It resolves that constructed path with `realpath` at `0xb754` and opens
   the resulting path using `O_RDWR` at `0xb79c`.

Relevant original C strings are at VAs `0x6ea8` (`/dev/hdf/`), `0x6ea2`
(`/dev/`), `0x6603` (`%s%s`), `0x6672` (`dev_mgr`) and `0x6525`
(`hdf_kevent`). The selection is based on **directory existence**, not on
trying both locations for each node. On a failed `realpath`, the inspected
path tries loading the service through the manager and retries that same path.

The pinned source's `adapter/khdf/linux/osal/src/osal_cdev.c` emits devnode
names `hdf/%s`. The donor library therefore supports source-style
`/dev/hdf/dev_mgr` and `/dev/hdf/hdf_kevent` without changing its transport
code. However, donor `hdf_peripheral.cfg` lines 12–13 apply ownership to flat
`/dev/dev_mgr` and `/dev/hdf_kevent`. The inspected system uevent rules have
no `/dev/hdf/*` alias definition, and a bounded search of the existing
selectively extracted text files and ramdisk tree found no HDF pathname
symlink creation. This is not a complete search of every donor partition.

Integration implication: preserve the real node topology and explicitly adapt
ownership/configuration or provide reviewed aliases. Merely creating an empty
`/dev/hdf/` while exposing only flat nodes changes the library's selection
and prevents those flat nodes from being selected. The library observation
does not by itself choose the kernel callback or prove an alias exists at boot.

## Ioctl numbers and transport fields

Mini-debug identifies `HdfSyscallAdapterDispatch` at `0xbbd0`, size 1252 bytes,
and `HdfDevEventListenTask` at `0xf42c`, size 3580 bytes. Actual ioctl call
sites in utils establish all six legacy command values:

| Wire value | Pinned-source name | Actual donor call VA(s) | Third argument |
|---|---|---|---|
| `0x6201` | `HDF_WRITE_READ` | `0xbf64` | Pointer to write/read descriptor |
| `0x6202` | `HDF_READ_DEV_EVENT` | `0xf7f0`, retry `0xfb14` | Pointer to write/read descriptor |
| `0x6203` | `HDF_LISTEN_EVENT_START` | `0xd924`, `0xe2ac` | Zero |
| `0x6204` | `HDF_LISTEN_EVENT_STOP` | `0xe820` | Zero |
| `0x6205` | `HDF_LISTEN_EVENT_WAKEUP` | `0xe294`, `0xe834` | Zero |
| `0x6206` | `HDF_LISTEN_EVENT_EXIT` | `0xc4d4` | Zero |

These are `_IO('b', n)` values with no encoded argument size. Do not replace
them with size-encoded `_IOW`/`_IOWR` commands merely because they take pointers.
Names in the table come from the independently pinned source; numbers and
arguments come from donor instructions.

At the dispatch call, the descriptor base is `sp + 8`. Observed stores/loads
match the following fields in pinned `struct HdfWriteReadBuf`:

| Relative byte offset | Width | Source field | Donor evidence VA |
|---:|---:|---|---|
| 0 | 4 | `writeSize` | `0xbf48` |
| 4 | 4 | `writeConsumed` | `0xbf48`, initialized to zero |
| 8 | 8 | `writeBuffer` | `0xbf58` |
| 16 | 4 | `readSize` | `0xbde4` |
| 20 | 4 | `readConsumed` | Zeroed `0xbf5c`, read after ioctl `0xbf84` |
| 24 | 8 | `readBuffer` | `0xbde0` |
| 32 | 4 | `cmdCode` | `0xbf60` |

The observed fields span 36 bytes; the pinned AArch64 C layout has 8-byte
alignment and `sizeof` 40, including four tail padding bytes. The donor's
stack placement is consistent with that layout. Only the listed fields have
independent semantic observations; neither the padding contents nor a 32-bit
compat process has been validated. Pointer slots are 64-bit numeric addresses,
not inline payloads. Dispatch returns negative `errno` after a negative ioctl
return (`0xbf90`–`0xbfe4`) and uses returned `readConsumed` to set reply length.

For event reads, donor code allocates 1024 bytes (`0xf770`), initializes the
read capacity with the matching constant at VA `0x6f08`, and passes the same
field layout. After ioctl failure it examines errno:

- `208` (`0xd0`, comparison `0xfb28`) enters the resize/retry path. It reads
  the descriptor's returned `readSize` (`0xfb30`), rejects sizes above 20480
  (`0xfb34`–`0xfb38`), allocates the returned required size and retries.
- `207` (`0xcf`, comparison `0xfda4`) takes the no-data success path.

These agree with source `-HDF_DEV_ERR_NORANGE` and `-HDF_DEV_ERR_NODATA`.
In particular, insufficient event capacity needs the required `readSize`
written back as well as the error. Substituting ordinary `ERANGE`/`ENODATA`
would not match these observed comparisons. Exact queue ordering, poll races,
restart behavior, malformed-descriptor handling and kernel-side permissions
still require kernel tests and runtime evidence.

## Raw SBuf and manager messages

The legacy kernel transport uses raw SBuf payloads, not the Binder parcel
representation used by the separate HDF IPC adapter. In the inspected utils:

- `SbufRawImplWriteBuffer` at `0x18f80` writes a 4-byte length and then data
  (`0x18fb8`–`0x18fdc`). Null data writes a zero length (`0x19064`–`0x19070`).
- `SbufRawImplWriteString` at `0x19230` computes `strlen + 1` (`0x1926c`–
  `0x19270`), writes the 4-byte length and the NUL-terminated bytes.
- `SbufRawImplWrite` at `0x19c0c` rounds each item to a 4-byte boundary
  (`0x19c4c`–`0x19c50`). Its growth limit is 524288 bytes (`0x19cb4`).
- `SbufRawImplReadBuffer` at `0x19354` consumes the 4-byte length then a
  rounded payload (`0x19470`–`0x194c8`, `0x19574`–`0x19590`).

These are bounded positive/null buffer observations, not a fuzzing result for
negative or malicious lengths. Payload bytes use this little-endian ELF's
native integer representation. An eight-byte integer is eight raw bytes;
raw item alignment is four, not an extra eight-byte alignment rule.

Actual donor wrappers bind `dev_mgr` and dispatch these service commands
inside `HDF_WRITE_READ`; these are **not additional ioctl numbers**:

| `cmdCode` | Observed wrapper | Input / reply observation | Call VA |
|---:|---|---|---|
| 0 | `HdfLoadDriverByServiceName` | Raw string service name; no reply | `0xaf9c` |
| 2 | `HdfGetServiceNameByDeviceClass` | 32-bit device class; reply SBuf | `0xb210` |
| 3 | `HdfListAllService` | No input; reply SBuf | `0xb460` |
| 4 | `HdfListAllDevice` | No input; reply SBuf | `0xb594` |

The pinned enum also declares command 1 as unload; this specific donor wrapper
inspection did not establish an unload call. The actual manager calls the
kernel list-device and list-service wrappers at executable VAs `0xe868` and
`0xe9a0`. Exact list reply record formats and service coverage have not been
fully recovered here. A successful empty list would not establish that real
Tapas drivers were registered.

## `hdf_kevent` object and acknowledgement

Mini-debug identifies `OnKEventReceived` at utils VA `0x1b7b8`, size 1280 bytes.
The receiver requires outer event/descriptor `cmdCode` **`0xfade`**
(`0x1b7ec`–`0x1b7f4`), then reads a SBuf buffer whose length must equal
**24** (`0x1b824`–`0x1b834`). Independently observed object fields are:

| Object offset | Width | Pinned-source meaning | Donor observation |
|---:|---:|---|---|
| 0 | 8 | `eventClass` | Read `0x1bae8`; AND with each callback's class filter |
| 8 | 8 | `syncToken` | Checked `0x1ba6c`; copied into acknowledgement `0x1bb78` |
| 16 | 4 | `eventid` | Passed to callback at `0x1bafc` |
| 20 | 4 | `reserved` | In source; length covers it, but donor does not inspect it here |

The receiver reads a string immediately after that SBuf buffer and supplies
it as callback content, using an empty string when null. With raw serialization,
the first four payload bytes hold 24, the following 24 bytes hold the object,
and the next raw item is the string length/data. The object may therefore be
only four-byte aligned within the serialized buffer; preserve field widths.

A nonzero token causes an eight-byte-capacity raw SBuf allocation (`0x1bb54`–
`0x1bb5c`), `WriteUint64(syncToken)` and service dispatch command **1**, with
no reply (`0x1bb78`–`0x1bb9c`). That acknowledgement travels through ioctl
`0x6201`; it is not ioctl command 1 with a token pointer. Zero token skips it.
This matches `adapter/khdf/linux/manager/src/hdf_kevent.c` and
`adapter/uhdf2/osal/src/osal_sysevent.c` in the pinned reference.

The actual `hdf_devmgr` registers class mask 2 at executable `0xfe50`–
`0xfe58`. Its mini-debug `ModuleSysEventHandle.cfi` at `0x100ec` checks class
bit 1 and maps event 0 to a `finit_module` syscall and event 1 to
`delete_module` (`0x102e0`–`0x10370`), after its module path checks. This
corroborates the reference's module class/install/remove values and is a real
userspace consumer of the event transport. No such operation was executed.
Power event production, timings, suspend/display ordering and completion waits
were not observed in a running donor.

## Comparison boundary and retained evidence

Reference source: `openharmony/drivers_hdf_core` at commit
`e14801f662a84540349248d843e7143dbb927b40`, fetched under
`work/hdf-port/sources/drivers_hdf_core`; inspected HEAD matches this pin.
The specific source anchors are:

- `interfaces/inner_api/core/hdf_io_service.h`: ioctl values, transport fields,
  manager command enum and pathname definitions.
- `framework/core/adapter/syscall/src/hdf_syscall_adapter.c`: userspace dispatch,
  event retry handling and pathname selection.
- `framework/utils/src/hdf_sbuf_impl_raw.c`: raw serialization.
- `interfaces/inner_api/utils/osal_sysevent.h`: 24-byte system-event object.
- `adapter/uhdf2/osal/src/osal_sysevent.c`: receiver and token acknowledgement.
- `adapter/khdf/linux/manager/src/hdf_kevent.c`: candidate kernel producer.

Matching the inspected wire values is evidence for retaining the real HDF
transport/core implementation. It does not justify replacing registration,
security decisions, events or hardware services with successful stubs.
Kernel adaptation still needs a Linux 6.18 build and tests, reviewed pointer
copying/length handling, actual Tapas driver/HDI integration and authorized
physical runtime validation. Proprietary extensions outside these bounded
functions, other donor architectures and behavior of uninspected libraries
remain unknown. All project runtime verification flags must stay false.

Ignored local artifacts under `work/donor-hdf-abi/`:

- `extraction.json`: each selected image path, size, output and SHA-256.
- `files/`: three selected libraries and their mini-debug data; existing manager
  mini-debug data, without copying or executing the manager.
- `evidence/`: headers, symbols, strings, full disassembly and bounded `focus-*`
  views for the specific observations above.
- `observations.json`: machine-readable offsets, ioctl/call VAs, source hashes
  and explicit false runtime/full-ABI flags.
- `evidence-manifest.json`: sizes and SHA-256 for retained local evidence.
- `rea-exports-evidence.json`: exported read-only REA evidence, including the
  complete export parent cited above.

For reproduction, `dump.erofs --cat` reads each exact regular-file path;
`readelf -SW/-Ws/-d` reads ELF structure, Python's standard `lzma` module
expands `.gnu_debugdata`, and `llvm-objdump -d --no-show-raw-insn` decodes the
original AArch64 bytes. None loads the proprietary libraries into a process.
