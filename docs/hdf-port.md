# Linux 6.18 HDF core source candidate

This is a source port of the real OpenHarmony HDF kernel framework, not a
working commercial HarmonyOS 7 device port. Patch
`patches/linux-6.18/0003-hdf-core-6.18.patch` adds the framework and Linux
transport to the pinned ACK 6.18 tree after patches 0001 and 0002. The kernel
compile, VM/device execution, commercial donor interoperability and Tapas
hardware support are unverified. No phone write was performed.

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

The local check applies all three patches after the bootstrap's exact KernelSU
edits to the exact ACK sparse inputs, checks all 172 installed file hashes,
and checks all 77 Kbuild source paths. It proves source application/object
closure only. Workspace checks and the existing 42 tests passed before series
integration. A complete ARM64 6.18 compile is required next; isolated
`drivers/hdf/` object compilation can locate early failures but cannot replace
full vmlinux linking and symbol checks.

After a successful compile, run actual VM tests for node publication, manager
queries, event listener start/stop/wakeup/exit, malformed pointers/sizes, queue
resize/empty behavior and PM event acknowledgement/timeout. Preserve those
results separately from commercial donor execution and physical Tapas evidence.
