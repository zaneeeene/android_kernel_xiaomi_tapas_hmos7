# Linux 6.18 HDF core source candidate

This is a source port of the real OpenHarmony HDF kernel framework, not a
working commercial HarmonyOS 7 device port. Patch
`patches/linux-6.18/0003-hdf-core-6.18.patch` adds the framework and Linux
transport to the pinned ACK 6.18 tree after patches 0001 and 0002. The kernel
compile passed in source run `47777240874`, including all 77 HDF C units and
full kernel linking. After correcting a guest Binderfs assumption, the minimal
HDF and token/Binder interface tests passed in ARM64 QEMU run `47784977543`.
That original checkpoint did not cover queued events or PM completion.
Concurrency, device execution, commercial donor interoperability and Tapas
hardware support remain unverified. No phone write was performed. Patches 0005–0008 add event and client-origin repairs. Their
separate full eight-patch compile passed in run `47799487292`; basic and real
queued-event/consumed-ACK/freezer tests then passed in VM run `47804503664`.
Those new scoped results are recorded in `hdf-event-integration.md` and
`provenance/native-vm-47804503664.json`; concurrency, hardware adapters and
commercial donor interoperability remain unverified.
The four-patch compile record is
`provenance/native-kernel-47777240874.json`; `native-vm.md` records the failed
first runtime attempt, harness correction and subsequent limited runtime pass.

## Source boundary and licenses

The framework comes from `openharmony/drivers_hdf_core`, commit
`e14801f662a84540349248d843e7143dbb927b40`, already locked by this project.
The secure C implementation comes from
`openharmony/third_party_bounds_checking_function`, commit
`61baa7a3eb9347efca58397d1d0504faa96d79f0` (upstream version 1.1.16).
The latter is the real bounds-checking implementation, not replacement stubs.

The imported framework has its original GPLv2/BSD-3-Clause notices; the Linux
adapter has its original GPLv2 notices. Individual public headers retain their
own notices. `drivers/hdf/LICENSE` includes the upstream license text and
scope statement. The full GPLv2 text from the exact ACK base is also retained
as `drivers/hdf/LICENSES/GPL-2.0`. The bounds-checking source retains its Mulan PSL v2 notices,
complete `drivers/hdf/securec/LICENSE` and `README.OpenSource`. The HDF source
license file also documents its upstream Apache license areas; this candidate
does not import its Apache user-space adapter implementations. Downstream
redistribution must retain these notices and satisfy the applicable licenses.

`hdf-core-source-sha256.json` records every imported source path, source SHA-256,
source Git blob SHA-1, final path and final SHA-256. It also records exact base
input digests, generated HCS artifacts and the patch digest. Source identity is
separate from compatibility. The upstream source checkout and kernel integration
submodule remain pristine.

## Implemented source paths

The self-contained Kbuild compiles 77 C translation units: manager/host and
service lifecycle logic, driver discovery, vnode transport, SBuf serialization,
HCS parsing, nine required Linux OSAL implementations, the original secure C
units, generated configuration and compile-time ABI checks. It needs no build
host checkout at an OpenHarmony-specific relative path.

`DeviceManagerStart()` publishes the real `dev_mgr` service, dispatching load,
unload, class query and service/device enumeration through upstream manager
logic. The vnode layer retains the upstream copy-in/copy-out, event queue,
listener/poll state and HDF error handling. It does not replace services with
fixed successful replies.

`HDF_KEVENT` is a real `HdfDriverEntry`. Its Bind/Init/Release callbacks are
registered through an actual compiled HCS device tree. The configuration
contains only the kernel event host/device, policy 2, preload 0 and mode 0660;
it represents no Tapas hardware peripheral. The ARM64 linker collects
`.hdf.driver` pointers in an aligned, retained read-only table with
`_hdf_drivers_start` and `_hdf_drivers_end`. It uses `KEEP` for linker garbage
collection and retains the table after init memory is freed.

The Linux OSAL includes actual memory, mutex, semaphore, spinlock, kthread,
time, workqueue and character-device operations, plus log adaptation. Peripheral
file/firmware/IRQ/timer implementations and hardware models are outside this
first candidate. No unsupported peripheral operation is reported as working.

## Functional changes from the pinned sources

1. `osal_cdev.c`: replace removed `ida_simple_get/remove` with
   `ida_alloc_range/free`, keeping the old exclusive upper bound by passing
   `HDF_MAX_CHAR_DEVICES - 1` as the new inclusive maximum. Include `linux/idr.h`
   explicitly. The existing const devnode callback already handles Linux 6.6+.
2. `securec.h`: include `linux/stdarg.h` in kernel mode and preserve the normal
   C-library header outside kernel mode. Public secure C signatures are intact.
3. `hdf_kevent.c`: make the legacy framebuffer notifier conditional, default
   disabled. Real Linux PM notifier delivery stays enabled. Track successful
   notifier registrations for failure cleanup, propagate registration failure,
   clear the published module on release, initialize the dispatch return value,
   and zero the event record's reserved field before sending it to userspace.
4. `osal_thread.c`: return the thread result through the real kthread wrapper
   instead of directly invoking task exit, preserving kthread exit/completion
   bookkeeping.
5. New local Kconfig, Kbuild, minimal HCS and ABI assertions replace the upstream
   product-directory build assumptions. Existing SBuf format, ioctl numbers,
   public APIs and manager command numbers are unchanged.
6. `hdf_vnode_adapter.c`: empty the reply before direct kernel-service dispatch
   and its validation exits; this dispatcher already owns its client and must
   not expose the vnode's private client pointer as reply data. Keep the
   context-consuming manager and device-node dispatchers intact.
7. `hdf_sbuf_impl_raw.c`: initialize the one to three bytes of raw SBuf alignment
   padding before publishing a successful write. This prevents an otherwise
   valid short reply from exposing a prior private pointer through stale padding.
8. Add matching declarations for eight existing external entry points and give
   23 proven source-private helpers/callbacks internal linkage. Supply the
   generated HCS entry-point declaration through a private header in Kbuild;
   generated C/HCB bytes and existing external function implementations stay
   unchanged. The compile-failure record below describes the scope and checks.

Separately, imported text is normalized to LF, has trailing spaces/tabs removed,
and has exactly one terminal newline so this stack passes strict git whitespace
checks. Original byte hashes remain recorded. Normalization is not counted as a
functional port change.

Exact ACK headers for the class devnode callback, IDA allocation/free, kthread
creation, scheduling, PM notifiers, semaphores and timekeeping were inspected
and hashed in provenance. This is an API signature check, not compilation.
No tasklet or timer API is used by the selected core.

`CONFIG_DRIVERS_HDF=y` selects this built-in candidate on ARM64/MMU.
`CONFIG_HDF_SUPPORT_LEVEL` defaults to 2.
`CONFIG_HDF_KEVENT_FB=n` is the default. Enable the latter only with built-in
fbdev (`CONFIG_FB=y`) and a tested framebuffer notification path. It supplies no
DRM panel/bridge notification integration. There is no module option because
initial discovery uses built-in linker entries.

## Reply context hardening and regression scope

The imported vnode service-call transport temporarily seeds its reply SBuf with
the address of the per-open `HdfDeviceIoClient`. `DeviceNodeExtDispatch` and
`DeviceSvcMgrDispatch` read that private context and flush the reply before
invoking their operations. `DeviceManagerDispatch` flushes its unused context
before command dispatch. `HdfKIoServiceDispatch` already has its own client,
but previously forwarded the seeded reply directly to the driver. A callback
that produced no output, including the kernel event callback, could therefore
leave eight address bytes available to the service-call copy-out.

The local repair adds `HdfSbufFlush(reply)` at direct kernel-service dispatch
entry, before its parameter/object validation and callback. It preserves the
actual callback, command, client, request data and return code. It does not
remove the private context needed by the other dispatchers or fabricate a
successful service reply.

A second source-level exposure exists in the raw serializer: flush resets its
read/write cursors without overwriting storage, and a one-byte write advances
the visible extent by four bytes. Previously those three padding bytes could
retain part of the private pointer even after a dispatcher flushed correctly.
`SbufRawImplWrite` now uses the imported, real `memset_s` to zero only that
padding after copying the payload and before advancing the visible write
position. Existing growth/bounds checks establish that the entire aligned
extent fits. Both the `memset_s` destination maximum and count are the padding
length, which is one to three bytes; failure returns `false` without publishing
the new extent. No replacement clear implementation is introduced.

The public `HdfSbufFlush` documentation says it clears SBuf data. All six
existing selected-core call sites flush replies: `DeviceNodeExtDispatch`,
`DeviceSvcMgrDispatch`, `DeviceManagerDispatch`, `GetDeviceServiceNameByClass`,
`ListAllService` and `ListAllDevice`. None is a rewind-and-reread operation.
`SbufRawImplMove` also calls the internal raw flush after transferring and
nulling its original storage. The repair leaves flush and move unchanged and
does not wipe caller-owned bound storage merely to reset a SBuf. The tradeoff
is a checked clear of at most three alignment bytes per unaligned write, rather
than a whole-buffer wipe on every flush. Wire sizes, alignment, payload bytes,
ioctl values and public signatures remain unchanged; previously unspecified
padding becomes zero.

`tests/test_hdf_reply_security.py` compiles and executes the actual imported raw
SBuf and secure-C implementations plus extracted, unchanged function bodies
from the current transport patch. Host-only fixtures supply allocation,
user-buffer copies, logging and surrounding device types; they are never
kernel inputs. The dispatch buffer uses the imported `HdfWriteReadBuf` layout.
The tests cover empty/error replies with nonzero output capacity and canaries,
validation exits, exact nonempty replies, one-byte reply padding, preserved
per-open device-node context, service-manager context order, bound-buffer reset
and move behavior. The original source fails the disclosure regressions; the
repaired source passes. Source provenance retains both upstream identities and
the two local adaptation digests.

These are host C regressions, not kernel or VM execution. The reviewed VM
oracle separately requires a real zero-token kernel-event completion request
with nonzero output capacity to return `readConsumed == 0` and leave its output
canary unchanged. A fresh compiled candidate must establish that result; an
older in-flight kernel run cannot validate this source change. This hardening
does not resolve synchronous-event address tokens, acknowledgement accounting,
character-device concurrency or commercial security-policy compatibility.

## 2026-12-07 strict-prototype compile failure and correction

Kernel workflow run `47758525055` failed while compiling the earlier HDF
candidate's actual `framework/utils/src/hdf_sbuf.c`. At
`2026-12-07T06:09:26Z`, Clang reported `-Werror,-Wmissing-prototypes` for
`HdfSBufWriteString16` at line 314, `HdfSBufObtainDefaultSize` at line 488 and
`HdfSBufRecycle` at line 549. This is a real kernel compile failure; that run
does not validate the corrected source or any later stage of the kernel build.
The retained failed-step log is
`work/build-failures/47758525055-failed.log`.

All three functions already exist in pinned upstream `hdf_sbuf.c`, with real
implementations matching the corresponding lowercase-`b` entry points. The
pinned public `hdf_sbuf.h` declares only the lowercase forms. The correction
adds exact declarations for the existing uppercase spellings to that same
header. It preserves their names, external linkage, signatures and bodies;
neither warning suppression nor removal of those entry points is used. Raw
SBuf still lacks UTF-16 operations, and both string16 spellings continue to
report that unsupported operation rather than inventing an implementation.

To identify related omissions before another full build, the selected 77 C
translation units and their imported headers were inspected for ordinary
external definitions and prior declarations. Cross-file raw SBuf constructors
now have declarations in `hdf_sbuf_impl.h`. The existing externally linked
`DevSvcManagerClntFreeInstance` and `HdfDeviceObjectRemoveService` also receive
matching declarations in their own headers. These functions remain externally
linked; no implementation or callback behavior changes.

Twenty-three other undeclared definitions are used only within their own
translation units, generally as callback targets. A complete search of the
pinned upstream C/header sources and all installed candidate C/headers found
no references outside those defining files and no symbol exports. Those
helpers now use `static`. The reference proof is retained in ignored
`work/hdf-prototypes/private-linkage-proof.json`; the source receipts retain
the original Git blob identity and the local adaptation for each affected file.

hc-gen's unmodified generated C contains the global
`HdfGetBuildInConfigData` definition but no include directives. A new private
`config/hdf_config.h` declares its exact signature. The self-contained HDF
Kbuild uses the directory-wide
`ccflags-y += -include $(srctree)/drivers/hdf/config/hdf_config.h`, avoiding
ambiguity over nested per-object CFLAGS names. The parser's existing weak
reference and the generated provider's normal definition remain intact. The
generated C and 488-byte HCB digests remain unchanged.

`tests/test_hdf_prototypes.py` compiles the actual SBuf translation unit and
real imported headers using `-Wall -Wextra -Werror -Wmissing-prototypes
-Wmissing-declarations`. Its linked caller uses the existing external SBuf
spellings with the real raw serializer and secure-C implementations, checks
allocation/read/write/recycle behavior and preserves the unsupported UTF-16
result. A separate strict compile checks the untouched generated C with its
real new declaration header. Only C types, allocation and logs use host-only
fixtures. The 77-unit source audit guards the remaining ordinary external
definitions against declarations in the selected project headers or earlier
in the same source. Macro expansion, conditional include visibility, Linux
APIs and full linking still require the real kernel compiler; this audit is
not a claim that all 77 kernel objects compile.

All seven prototype tests pass locally. Their host results do not replace a
kernel build. Source run `47777240874` subsequently resolved this failure with
the actual 77-unit HDF Kbuild and full Image pass. Eight-patch run `47799487292`
repeated that real compile with the event layers selected. The separate basic
and PM runtime scopes are recorded at the beginning of this document.

The next actual attempt, `47763735455`, passed source/config selection but its
early HDF target failed on the original `HdfSbufConstructorGet` static helper's
`-Wunused-function` diagnostic. Both callers were already excluded under
`__KERNEL__`; the constructor map and weak IPC declarations existed only for
that nonkernel lookup. The reviewed correction wraps this whole nonkernel
group in one matching guard. Raw constructor declarations remain available,
and no function body changes. A strict host compile of the actual Linux SBuf
branch passes; removing the guard reproduces the original diagnostic.
Preprocessed ordinary-userspace and LiteOS output remains byte-identical.
The source receipt records the guard as a local adaptation.

All four patches strictly applied after the generated KernelSU edits against
ten exact ACK inputs, with all 173 HDF installed files matching their hashes.
A separate lexical audit inspected 77 selected translation units and found no
additional explicit Linux-only unused-helper mismatch. These checks and all
93 repository tests pass locally. They do not establish a complete kernel
compile. Retained evidence is under `work/hdf-linux-compile/`; failed-run
identity and artifact checks are in [build failures](build-failures.md).

## Configuration generation

The checked-in C blob was generated, not handwritten, using hc-gen 0.7 from the
same pinned HDF source. Its 488-byte aligned HCB was also successfully decompiled
and contains the intended `HDF_KEVENT` service and manager match attributes.
The binary HCB is an ignored intermediate; its digest is in provenance.

On this native ARM64 Termux host, libc++ `ifstream::readsome()` reports no
available file bytes at initial read. A copied host tool changes only
`Lexer::FillBuffer()` to `read()` followed by `gcount()`. This makes the compiler
read the source; it changes neither HCS grammar nor bytecode generation. The
pinned upstream checkout is untouched. The host tool patch is recorded beside
the kernel patch and is not a kernel-series entry.

To regenerate from a clean pinned source checkout and patched host compiler:

```sh
hc-gen -b -a -i -o hdf_config hdf.hcs
hc-gen -d -o roundtrip hdf_config.hcb
```

Copy the resulting `hdf_config_hex.c` into `drivers/hdf/config/`, normalizing a
missing terminal newline. Verify the generated C and HCB SHA-256 values against
provenance before changing the kernel patch. The generated function is the real
`HdfGetBuildInConfigData()` consumed by the HCS parser.

## Donor agreement and remaining validation

`docs/donor-hdf-abi.md` records the bounded static inspection of the actual
HarmonyOS 7 donor. It corroborates ioctl values 0x6201–0x6206, the AArch64
40-byte dispatch layout, the 24-byte event record, event command 0xfade and
several manager commands. This candidate adds compile-time size/offset/value
assertions for those transport facts. That observation does not verify every
service, authorization rule, error path or runtime behavior.

The source's character-device namespace is `/dev/hdf/`. The inspected donor
library prefers that namespace when it exists and falls back to `/dev/`.
Donor init rules naming flat `/dev/dev_mgr` and `/dev/hdf_kevent` still require a
reviewed ownership/label adaptation or aliases; path lookup agreement does not
supply those permissions or SELinux policy.

Review and test the upstream character-device lifetime/concurrency paths,
open-client event acknowledgement accounting and synchronous event token
handling before treating this as production ready. In particular, the upstream
synchronous event token is derived from a kernel object address; replacing it
with an opaque identifier without changing its u64 wire slot is an outstanding
hardening item. Hardware bridges and commercial security policy are also
outstanding. Merely creating correctly named files would not close those gaps.

The local check applies the native series after the bootstrap's exact KernelSU
edits to the exact ACK sparse inputs, checks all 173 installed file hashes,
and checks all 77 Kbuild source paths. It proves source application/object
closure only. Workspace checks and the then-existing 42 tests passed before
series integration. Subsequent source run `47777240874` passed the complete
ARM64 6.18 build, not only the isolated `drivers/hdf/` target. That result is
specific to its recorded stack; the newly selected event-delivery repairs
have no kernel compiler or runtime evidence yet.

After a successful compile, run actual VM tests for node publication, manager
queries, event listener start/stop/wakeup/exit, malformed pointers/sizes, queue
resize/empty behavior and PM event acknowledgement/timeout. Preserve those
results separately from commercial donor execution and physical Tapas evidence.
