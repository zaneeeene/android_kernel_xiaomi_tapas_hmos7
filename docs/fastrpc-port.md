# FastRPC source verification and quarantined compiler route

The exact missing stock output is `frpc-adsprpc.ko`. The pinned integration
carries its real Qualcomm 5.15 driver under `patches/adsprpc-515`, but the
baseline route does not invoke it. The source inspection on 2026-12-07 found
memory-ownership defects that prevent claiming a safe 6.18 port. This work
therefore adds a **source-verification and compiler-diagnostic route**, not an
enabled or completed driver.

No output is published to `k618/soc` or `k618/tpmods`, no coverage exception is
added, and the 95-occurrence retained baseline ledger is unchanged. A
successful diagnostic make still returns failure status until the recorded
ownership blockers have been resolved and reviewed. HarmonyOS 7 boot,
commercial userspace/HDI compatibility, firmware protocols, secure-world
behavior and physical Tapas operation remain unverified.

## Pinned inputs and target evidence

`patches/fastrpc/source.json` records the complete inventory, SHA-256 and byte
length of all **14** carried source/header/build files at integration commit
`1f827a7e2a48521534a1e8eccf115a56d91b0246`. It also records the source URLs,
SHA-256 and lengths of **25** positive primary-source ACK/SoC API references.
The relevant immutable repositories are:

| Input | Exact revision / scope |
| --- | --- |
| Integration carrying the driver | `SanketRohilla/android_kernel_xiaomi_sm6225_6.18`, `1f827a7e2a48521534a1e8eccf115a56d91b0246`, complete `patches/adsprpc-515` subtree |
| ACK | `android.googlesource.com/kernel/common`, `ff4a6c3bb0f471a9dd186293a47b62c83829b97d`, Linux 6.18.32 |
| SoC source | `OnePlusOSS/android_kernel_oneplus_sm8850`, `fc30e54174d254ff7f33622a9278e4435f6718d2`; prepared reconstruction HEAD tree `3ddaf72a978d520b5ce6aa5e25d5a21d13f9787f` |
| Clang | `platform/prebuilts/clang/host/linux-x86`, `4a7d0a5e443c27d8f68fbd46abfab464e1355a69`, `clang-r584948c` |

The code is identified as **integration-carried**. No original-source donor
identity or unreviewed equivalence to Xiaomi/OPlus variants is invented.
`adsprpc_socket.c` is inventoried but is not selected: the original Kbuild
selects exactly `adsprpc.o`, `adsprpc_rpmsg.o` and `adsprpc_compat.o`.

The retained public Tapas reference base DTB1 has SHA-256
`80178083ca03f9c6726a85d863dd5b6500a270a84779b5e765477fa27afc00c4`.
The manifest records all **16** FastRPC-compatible nodes, including:

- `/soc/remoteproc-adsp@ab00000/glink-edge/qcom,msm_fastrpc_rpmsg`,
  compatible `qcom,msm-fastrpc-rpmsg`;
- the corresponding CDSP RPMSG node;
- `/soc/qcom,msm_fastrpc`, compatible `qcom,msm-fastrpc-compute`;
- its thirteen `qcom,msm-fastrpc-compute-cb` context-bank nodes.

Their local `status` is absent. This DTB was examined individually, without
overlay application, and does not establish effective merged status or the
identity of the user's physical unit. The driver's RPMSG OF table contains
the exact downstream compatible. Its platform match table contains the
compute/context-bank compatibles; it does not itself have a
`MODULE_DEVICE_TABLE(of, ...)` declaration. Consequently output identity
checks require the real RPMSG alias, not a fabricated compute alias.

The ACK's separate `drivers/misc/fastrpc.c` binds `qcom,fastrpc` and
`qcom,fastrpc-compute-cb`. Its UAPI and source are recorded as review references,
not renamed to `frpc-adsprpc.ko` or accepted as a replacement for the downstream
driver's device ABI.

## Exact source/API blockers

These are source-reviewed issues, not fabricated compiler failures or claims
that every downstream facility disappeared in upstream Linux.

1. **Reclaim before release.** In carried `adsprpc.c:698-711`, failed
   `hyp_assign_phys()` reclaim is logged and execution continues to
   `dma_free_attrs()`. At `1001-1020`, the corresponding failure continues to
   DMA-BUF unmap/detach/put. When those VMID branches are active, release can
   make pages reusable while the DSP may still own/access them. The pinned
   ACK FastRPC's `fastrpc_free_map()` returns immediately on failed reclaim,
   retaining the mapping. Fixing the carried driver requires a review of all
   assign/reclaim, unwind, SSR/PDR and asynchronous lifetimes, including a
   quarantine/retry strategy; a one-line return is not assumed sufficient.
2. **SCM argument bounds and ownership state.** The carried
   `k618_rpc_compat.h:10-26` checks only `dest_nelems > 8`. It does not reject
   negative/empty counts, NULL arrays, source VMIDs outside the `BIT_ULL`
   range, or invalid regions. It discards the source bitmap that
   `qcom_scm_assign_mem()` updates on success. The pinned legacy HLOS VMID and
   permissions are numerically compatible with ACK (`HLOS=3`, R/W/X=4/2/1);
   the problem is not an asserted constant mismatch. A secure-monitor return
   is actually propagated; no fake-success SCM function is added here.
3. **Cache and IOVA policy.** `k618_rpc_compat.h:32-50` defines
   `DMA_ATTR_SYS_CACHE_ONLY` to zero and makes
   `iommu_dma_enable_best_fit_algo()` unconditionally succeed as a no-op.
   The cache behavior requires a real target DMA/SMMU mapping review. The
   best-fit allocator option concerns IOVA allocation policy and should be
   separately justified or removed with explicit semantics. Neither is
   silently promoted as implemented functionality by this route.
4. **DMA reservation locking.** The carried driver uses
   `dma_buf_map_attachment()`/`dma_buf_unmap_attachment()` directly without
   an evident surrounding reservation lock in the inspected call paths.
   Pinned ACK `drivers/dma-buf/dma-buf.c` asserts the reservation lock for
   those calls and provides `*_unlocked()` wrappers; its own FastRPC uses
   the wrappers. Replacing all calls by text is not a locking audit.
5. **Real ownership-provider dependency.** The pinned SoC's
   `include/linux/mem-buf.h` declares
   `mem_buf_dma_buf_exclusive_owner()` under actual
   `CONFIG_QCOM_MEM_BUF_DEV`. Its disabled inline returns false. The
   diagnostic preflight requires both actual evaluated `=y`/`=m` and the
   compiled exported symbol. A forced feature macro or false/true ownership
   stub cannot satisfy this requirement.

ACK **does** carry `struct dma_buf_attachment::dma_map_attrs` and
`dma_buf_begin_cpu_access_partial()`/`dma_buf_end_cpu_access_partial()` in
the pinned `include/linux/dma-buf.h`. These are not claimed as missing APIs.
The pinned SoC really supplies the mem-buf, secure-buffer, IPC logging,
minidump, ramdump and downstream remoteproc trace headers that ACK alone does
not supply. Its `secure_buffer.h` no longer provides `hyp_assign_phys()`;
the carried shim uses the real ACK `qcom_scm_assign_mem()` instead. All
minimum audited dependency exports, including
`__register_rpmsg_driver` with its actual spelling, are checked in the compiled
GKI/SoC symbol tables; full unresolved-symbol closure remains modpost's job.

No C or H source is patched in this batch. A hypothetical patch that merely
silences warnings, turns ownership classification into a constant, removes
failed secure calls, or frees after failed reclaim would not close these
issues.

## Reproducible commands

The source-only commands work without a full kernel build:

```sh
python3 -B tools/fastrpc_build.py source-check \
  --integration kernel/sm6225 \
  --receipt work/fastrpc-port/source-check.json

python3 -B tools/fastrpc_build.py prepare \
  --integration kernel/sm6225 \
  --destination work/fastrpc-port/fresh-source
```

The first validates the exact pristine integration commit, the complete Git
subtree inventory and both committed and working-file bytes. The second
requires a new destination; it copies C/H files byte-for-byte, preserves the
original descriptor as `Kbuild.carried`, writes the scoped strict `Kbuild`,
and hashes every generated input in `source-receipt.json`. Existing folders
are never reused, and stale objects cannot qualify as a new attempt.

For a reproducible recheck of the locally retained reference audit, add
`--references work/fastrpc-port` and
`--target-dtb work/tapas-stock/structure-audit/base-dtbs/001.dtb` to
`source-check`. The reference directory contains `ack-reference/<path>` and
`soc-reference/<path>` as listed in the manifest. These optional arguments
validate actual retained bytes and all recorded node properties; without
them the receipt explicitly says the target reference was not revalidated.
The tool performs no automatic network acquisition.

On an existing prepared x86-64 Linux builder, after a real GKI and SoC compile,
invoke this standalone command **inside the existing verified resource
boundary**:

```sh
python3 -B /path/to/repository/tools/fastrpc_build.py diagnose \
  --integration /path/to/repository/kernel/sm6225 \
  --build-root "$BUILD_ROOT" --jobs 4
```

The enclosing verifier must supply `K618_LIMITS_VERIFIED=1`; setting an
environment variable manually is not resource-limit verification. The helper
does not change the integration/CI dispatcher, run Gate 4, reset its outputs,
dispatch hosted jobs, fetch firmware, flash or load modules. Jobs are limited
to one through four.

The preflight requires the pinned prepared ACK/SoC/toolchain identities,
hash-checked critical headers, actual `.config` and matching generated GKI
`autoconf.h`, compiled release and nonempty GKI/SoC `Module.symvers` files.
`CONFIG_MODULES=y`, `CONFIG_MODVERSIONS=y` and the actual DMA/RPMSG/PDR/SCM
options must be present. CRC/provider conflicts and missing minimum audited
exports fail closed. An independently generated dependency-only header
exposes only real evaluated SoC options that the compiled GKI lacks; it
contains no functions or compatibility stubs.

The real command is `make -C <ACK> O=<GKI> M=<fresh-source> ARCH=arm64
LLVM=1 LLVM_IAS=1 W=1 ... modules`. Its source-local Kbuild enables
`-Werror -Wmissing-prototypes -Wmissing-declarations`. The old
`-Wno-format`, `-Wno-implicit-fallthrough` and `-Wno-missing-prototypes`
flags are not inherited. Modpost warning/no-final modes are explicitly empty,
and inherited `MAKEFLAGS`, `KCFLAGS`, `CFLAGS_MODULE` and other build overrides
are excluded from the compiler environment. The preserved driver/shim may
therefore fail at real compiler/API diagnostics; none are preemptively
rewritten away.

Each attempt creates `k618/fastrpc-attempts/attempt-*/result.json` and, once
make runs, `build.log`. Receipts preserve source/tool/input hashes, the exact
command, make invocation and raw exit status, log digest, safety findings,
and quarantined `.ko` candidates. A make/modpost failure is returned as a
nonzero status even if a `.ko` exists. Make success additionally requires
unchanged inputs and exactly `frpc-adsprpc.ko`, ELF64 little-endian AArch64
ET_REL, real module/symbol sections, normalized module name `frpc_adsprpc`,
the compiled GKI vermagic and the actual RPMSG compatible alias. An identity
match still returns exit **2**, status
`compiled-diagnostic-blocked-unsafe`, and `coverage_eligible=false`.
`module_compiled=true` in that case means only that this isolated compiler
attempt produced the identified file; it is not deployment acceptance.

## Validation performed locally

- Source verification passed for all 14 carried files, all 25 downloaded
  positive ACK/SoC API references and all 16 retained target-reference nodes.
- Fresh materialization passed; every carried C/H byte and the original
  Kbuild hash were retained, with a separately generated strict descriptor.
- Fifteen focused host tests cover source drift, manifest paths/pins, actual
  dependency config/exports, header/autoconf/toolchain checks, strict command
  construction, make/modpost failure propagation, ELF identity failures,
  changed build inputs, and the unconditional coverage/publication barrier.
  ELF and compiler-success fixtures are synthetic test data only.
- A real local diagnostic invocation with the resource-boundary environment
  set stopped at the honest missing prepared ACK checkout in
  `work/fastrpc-port/unprepared-builder/k618/ws/common`. Its receipt says
  `make_invoked=false`, `make_exit_code=null`, `module_compiled=false` and
  `status=preparation-failed`. The retained CI artifact supplies `.config`,
  symbols and release but not a complete prepared source/toolchain/generated
  header workspace. This is **not** a FastRPC compiler failure.

No real FastRPC Kbuild/modpost run, new loadable FastRPC output, memory
ownership test or secure-world/device test was completed locally. The next
substantive source step is to implement and review the real ownership and
locking transitions, then use the strict diagnostic output on a complete
builder to drive bounded compiler/API patches. Source verification alone
does not reduce the missing-driver count.
