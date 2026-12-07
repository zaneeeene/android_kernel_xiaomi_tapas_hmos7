# Build failures and recovery evidence

These records describe actual build attempts. A fixed host problem or successful
Android baseline compile does not establish HarmonyOS 7 compatibility, device
boot, or complete hardware support.

## 2026-12-06 — Rust bindgen loaded the host libclang

### Attempt and outcome

| Item | Observed value |
| --- | --- |
| Workflow run | [47660653613](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47660653613) |
| Project commit | `29f0dfe3c9201fb6ef66c5ffecd255657c27d22a` |
| Requested scope | `full`, Android kernel baseline |
| Integration source | `SanketRohilla/android_kernel_xiaomi_sm6225_6.18` at `1f827a7e2a48521534a1e8eccf115a56d91b0246` |
| ACK source | `ff4a6c3bb0f471a9dd186293a47b62c83829b97d`, Linux 6.18.32 |
| Started / completed | `2026-12-06T14:24:29Z` / `2026-12-06T14:36:51Z` |
| First failing step | `Build display and KGSL baseline (includes Gate 4)` |
| Result | Failure during kernel Rust binding generation; no Image produced |

Checkout, hosted-runner cleanup, dependencies, host preflight and pinned source
bootstrap completed successfully. Host preflight recorded Linux x86-64, no
reported prerequisite errors and 115.84 GiB free disk. Kernel configuration and
the resource-limited make invocation started. The failure occurred in the GKI
kernel build, before the SoC, display or KGSL compile results could be established.

### Decisive evidence

The retained `build/k618/gki-build.log` reports:

```text
1214: ***   libclang version: 18.1.3
1215: ***   Clang version:    22.0.1
1225: error: unknown warning option '-Wno-default-const-init-unsafe' [-Werror,-Wunknown-warning-option]
1226: error: unknown warning option '-Wno-unterminated-string-initialization'
1235: ... rust/Makefile:377: rust/bindings/bindings_generated.rs] Error 1
1241: ... rust/Makefile:397: rust/bindings/bindings_helpers_generated.rs] Error 1
```

`build/k618/gki-rust.log` independently records the same version mismatch.
The mismatched library is a host toolchain selection problem: bindgen selected
libclang 18.1.3 although the pinned compiler is Clang 22.0.1. The older parser
does not understand warning options accepted by the selected compiler. No
hardware-driver failure is established by this attempt.

### Pinned library location and required correction

The pinned compiler repository is
`platform/prebuilts/clang/host/linux-x86` at
`4a7d0a5e443c27d8f68fbd46abfab464e1355a69`. Its
[Gitiles library inventory](https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86/+/4a7d0a5e443c27d8f68fbd46abfab464e1355a69/clang-r584948c/lib/)
contains a regular `libclang.so`, Git blob
`bb897f647cb12fd16d57678549bce51bad4c3322`. The directory also includes
`libLLVM.so`, `libc++.so.1` and `libc++abi.so.1`; it is named `lib`, not `lib64`.

The minimal correction is to supply this exact directory to bindgen:

```sh
LIBCLANG_PATH="$BUILD_ROOT/k618/ws/prebuilts/clang/host/linux-x86/clang-r584948c/lib"
```

Pass it explicitly to the build environment **after the sudo/systemd boundary**
in every resource-wrapper execution branch. Merely setting it on the outer
workflow process is insufficient when sudo filters the environment. Preserve
the pinned integration source by applying the correction in a recorded build
overlay. Do not disable Rust, remove `-Werror`, or suppress the unknown-warning
diagnostics to conceal this mismatch.

A retry must use the corrected project commit and retain its own run identity.
Verify matching Clang/libclang versions in `gki-rust.log`, successful Rust
binding generation, and the actual subsequent compile results. The original
run remains failed; this record does not claim the correction has passed a
kernel build.

### Preserved diagnostics

| Item | Value |
| --- | --- |
| Artifact | `baseline-full-47660653613-not-a-rom` |
| Artifact ID | `15992514334` |
| Archive size | 77,243 bytes |
| GitHub-reported archive digest | `sha256:6177bba2a6813208e84c8e875625dbc136b3d488956095ae1b45c5b2690fdac6` |
| Hosted artifact expiry | `2026-12-20T14:36:37Z` |
| Ignored local copy | `local/builds/47660653613/` |

The artifact was downloaded locally and all 13 files listed in its
`SHA256SUMS` were verified. Those checks validate the retained file digests;
they do not authenticate a kernel build that did not complete. The local copy
includes bootstrap, host-preflight, configuration, Rust and make diagnostics,
the generated kernel release, and scope/source receipts. It contains no Image
or rebuilt module payload.

Read-only retrieval commands:

```sh
gh run view 47660653613 --repo zaneeeene/android_kernel_xiaomi_tapas_hmos7 --log-failed
gh run download 47660653613 --repo zaneeeene/android_kernel_xiaomi_tapas_hmos7 \
  --name baseline-full-47660653613-not-a-rom --dir local/builds/47660653613
```

Choose an empty download directory if retrieving the artifact again. Raw
diagnostics remain ignored local evidence and are not committed into source.

## 2026-12-06 — Native patch conflicted with generated KernelSU entries

### Attempt and outcome

| Item | Observed value |
| --- | --- |
| Workflow run | [47661759762](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47661759762) |
| Project commit | `84db08e2a076dfb8790fbf9d116e6183952a4989` |
| Requested scope | `gate4`, `native_abi: true` |
| Started / completed | `2026-12-06T14:35:30Z` / `2026-12-06T14:46:08Z` |
| First failing step | `Build first-stage baseline` |
| Result | Native patch application failed before native kernel compilation |

This run completed pinned source bootstrap and reached the generated integration
hook. At `2026-12-06T14:46:02Z`, `gate4.log` reported:

```text
ERROR: Patch does not apply to the actual generated tree: 0001-ohos-access-token-binder-6.18.patch
error: patch failed: drivers/Kconfig:251
error: drivers/Kconfig: patch does not apply
error: patch failed: drivers/Makefile:197
error: drivers/Makefile: patch does not apply
```

The native patch used end-of-file context in those two files. Before the native
hook, the pinned `kernel-6.18/k618_gki.sh` adds KernelSU's Kconfig source and
Makefile object entry at their ends. Consequently, a patch applicable to the
pristine ACK files no longer applied to the actual generated files. The hook
stopped the build rather than continuing with a baseline kernel, as required.
This failure did not reach Rust binding generation, so it does not verify or
disprove the separate libclang correction above.

The narrow correction is to anchor these two native patch hunks to stable
interior context unaffected by the KernelSU insertion. Test application against
both pristine ACK files and files with the actual generated KernelSU additions.
Keep the native hook after upstream transformations: moving the complete stack
earlier without checking the upstream reset/check-out steps could erase changes
to other patched files. Update the patch SHA in `series.json` after a reviewed
change, and retain a new run ID for its compile result.

### Preserved diagnostics

| Item | Value |
| --- | --- |
| Artifact | `baseline-gate4-47661759762-not-a-rom` |
| Artifact ID | `15993545966` |
| Archive size | 5,822 bytes |
| GitHub-reported archive digest | `sha256:7da457f099149061d446997dba06484e541a88303d17e55ffb817d3633526d02` |
| Hosted artifact expiry | `2026-12-20T14:46:02Z` |
| Ignored local copy | `local/builds/47661759762/` |

The diagnostics were downloaded locally and all eight files listed in their
`SHA256SUMS` were verified. There is no native Image or native ABI compile-success
claim from this attempt.

## 2026-12-07 — HDF utility definitions lacked prior prototypes

| Item | Observed value |
| --- | --- |
| Workflow run | [47758525055](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47758525055) |
| Job | `146427332546` |
| Project commit | `18ebf86eca6ee56234680b909a4c982794f16aff` |
| Requested scope | `gate4`, `native_abi: true` |
| Started / completed | `2026-12-07T05:44:28Z` / `2026-12-07T06:09:39Z` |
| First failing step | `Build first-stage baseline` |
| Result | HDF C compile failure; no Image or completed module payload |

Bootstrap and workspace/host validation passed. The native receipt confirms all
four patches applied against ACK `ff4a6c3bb0f471a9dd186293a47b62c83829b97d`.
The final config retains `CONFIG_ACCESS_TOKENID=y`, `CONFIG_BINDER_SENDER_INFO=y`,
`CONFIG_DRIVERS_HDF=y` and C Binder, with the Rust Binder alternative disabled.
That establishes source/config selection, not a successful kernel build.

The retained `build/k618/gki-build.log` reports three fatal diagnostics in one
translation unit:

```text
drivers/hdf/framework/utils/src/hdf_sbuf.c:314:6: error: no previous prototype for function 'HdfSBufWriteString16' [-Werror,-Wmissing-prototypes]
drivers/hdf/framework/utils/src/hdf_sbuf.c:488:17: error: no previous prototype for function 'HdfSBufObtainDefaultSize' [-Werror,-Wmissing-prototypes]
drivers/hdf/framework/utils/src/hdf_sbuf.c:549:6: error: no previous prototype for function 'HdfSBufRecycle' [-Werror,-Wmissing-prototypes]
```

The pinned HDF implementation already defines those capital-`B` entry points,
but its selected public header declares only the other spellings. The required
repair is accurate prior declarations for the existing functions, preserving
their operations and linkage. Do not disable missing-prototype warnings or
drop the interfaces. Other HDF translation units need the same declaration
audit rather than assuming these are the only missing prototypes.

The generated native build overlay now runs the real `drivers/hdf/` Kbuild
target after config verification and before the full Image/modules build,
using the same compiler variables and resource boundary. It retains
`gki-hdf-precompile.log` and stops on failure. Baseline-only builds are unchanged.
This catches HDF errors earlier; its host control-flow regression is not a
kernel compile pass. The next native attempt must establish both HDF compile
and the complete Image/module result before any VM test is admitted.

The failed run used HDF patch digest
`fa191c3b52507ac13c52c951768135eda49b28dfb529afbdf686025bc04a43e2`.
The subsequently published reply-disclosure repairs were not in that build.
No VM workflow was dispatched against the failed or stale candidate, and no
donor UAPI test, HDF runtime test or physical-device result is established.

| Preserved diagnostics | Value |
| --- | --- |
| Artifact | `baseline-gate4-47758525055-not-a-rom` |
| Artifact ID | `16033414905` |
| Archive size | 115,591 bytes |
| GitHub-reported archive digest | `sha256:b6b43f85be1f8a3ab5a85a662981173b5ee4f10caee559fe7823d403bbd53358` |
| Hosted expiry | `2026-12-21T06:09:26Z` |
| Ignored local copy | `local/builds/47758525055/` |

The artifact was downloaded once; all **15** listed `SHA256SUMS` entries passed.
As with the other `gh run download` records, the archive digest is GitHub's
reported value, not a separately retained ZIP hash. The raw failed-step log is
also retained at `work/build-failures/47758525055-failed.log`.

## 2026-12-07 — Linux HDF build included a userspace-only constructor helper

| Item | Observed value |
| --- | --- |
| Workflow run | [47763735455](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47763735455) |
| Job | `146444009389` |
| Project commit | `bec4750e7b991d60ff22b4a465426f1107582a27` |
| Requested scope | `gate4`, `native_abi: true` |
| Started / completed | `2026-12-07T06:26:16Z` / `2026-12-07T06:35:31Z` |
| First failing step | `Build first-stage baseline`, early `drivers/hdf/` target |
| Result | HDF C compile failure before the full Image/modules build |

Pinned source bootstrap passed. The retained native receipt records all four
patches as applied, including HDF digest
`7b0a4117c8ab3d10c32df53ecfa32c8c16a096de624fa4b9e2f7c0f8a2cf3c0d`.
The final config retains C Binder, access tokens, sender information and HDF;
Rust Binder is disabled. The earlier missing-prototype diagnostics did not
recur in the retained compiler output. This does not establish a complete HDF
compile because the early target stopped on a different diagnostic:

```text
drivers/hdf/framework/utils/src/hdf_sbuf.c:110:41: error: unused function 'HdfSbufConstructorGet' [-Werror,-Wunused-function]
```

The original source compiles this static constructor-selector helper in the
Linux kernel branch even though both of its call sites are outside
`__KERNEL__`. The prior strict host regression selected `__LITEOS__`, so it
could verify the public declarations without exercising that kernel-only
preprocessor boundary. Preserve the nonkernel IPC constructor behavior and
guard the userspace-only declarations and helpers consistently. Add a strict
compile of the actual SBuf source's Linux branch; do not suppress the warning
or add a fake call solely to hide it.

The early HDF target stopped as intended; no full kernel build, Image,
completed module payload, UAPI test execution or VM run resulted from this
attempt. Its empty `module-names.txt` agrees with that scope. A subsequent
attempt must use the reviewed correction and retain its own run identity.

| Preserved diagnostics | Value |
| --- | --- |
| Artifact | `baseline-gate4-47763735455-not-a-rom` |
| Artifact ID | `16035103045` |
| Archive size | 82,519 bytes |
| GitHub-reported archive digest | `sha256:fe89af481af4f3dabc9f94c3d2a01e054f6dbc61e045b09524e8c68de489fc39` |
| Hosted expiry | `2026-12-21T06:35:19Z` |
| Ignored local copy | `local/builds/47763735455/` |

The artifact was downloaded once and all **15** `SHA256SUMS` entries passed.
The archive digest is GitHub's reported value; no separate ZIP was retained.
The exact early compile log is retained as
`build/k618/gki-hdf-precompile.log`, with the failed-step log separately under
`work/build-failures/47763735455-failed.log`. These records were read back before
changing the source; the failed job was not replayed unchanged.

## 2026-12-07 — Host regression expected Clang's diagnostic spelling

Native run
[47767712330](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47767712330)
selected commit `9249854137c9349e011187e23ba3eb44e9c00c07` and completed as
failed at `2026-12-07T06:59:29Z`, before bootstrap or kernel compilation.
The host validation ran 93 tests, with one failure and one offline-cache
skip. The sole failure was the negative SBuf regression's diagnostic-string
assertion. GCC correctly rejected the original unguarded helper:

```text
error: 'HdfSbufConstructorGet' defined but not used [-Werror=unused-function]
```

The assertion expected Clang's `-Wunused-function` spelling; GCC emits
`-Werror=unused-function`. The correction accepts those two warning-option
forms while still requiring a nonzero compile result and the exact helper
name. The repaired Linux source's positive compile, nonkernel equivalence
checks and other tests passed in that failed validation run. The kernel patch
bytes are unchanged by this test-portability correction. The seven prototype
tests pass again on the local compiler after the assertion repair; the next
hosted run must supply GCC and actual kernel-build results.

Artifact `baseline-gate4-47767712330-not-a-rom`, ID `16036704772`, is 5,421
bytes with GitHub-reported ZIP digest
`sha256:fb6b73b6dd31c03bb80b2442dc270d7307aa0ca502e4235f7188cb16eee57691`.
It expires `2026-12-21T06:59:22Z`. It was downloaded once to
`local/builds/47767712330/`; all four listed `SHA256SUMS` entries passed.
It contains only host-test/workspace/scope diagnostics and an empty module
list. No kernel compile or VM result can be inferred from this attempt.

## 2026-12-07 — HDF device cleanup needed an intentional fall-through annotation

| Item | Observed value |
| --- | --- |
| Workflow run | [47769958295](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47769958295) |
| Job | `146463809301` |
| Project commit | `7e6079b03f34e6e0cc00949f60241be33b5118d2` |
| Requested scope | `gate4`, `native_abi: true` |
| Created / terminal update | `2026-12-07T07:12:31Z` / `2026-12-07T07:21:54Z` |
| First failing step | `Build first-stage baseline`, early `drivers/hdf/` target |
| Result | HDF C compile failure before the full Image/modules build |

Hosted validation passed all 124 tests with GCC. Bootstrap and all four native
patch applications succeeded. The real HDF Kbuild target advanced through the
corrected SBuf objects and reached device-node cleanup. Its retained log reports:

```text
drivers/hdf/framework/core/host/src/hdf_device_node.c:246:9: error: unannotated fall-through between switch labels [-Werror,-Wimplicit-fallthrough]
```

`HdfDeviceNodeDestruct()` intentionally falls through from `DEVNODE_LAUNCHED`
after `HdfDeviceUnlaunchNode()` into the `DEVNODE_INITED` resource cleanup.
Adding a `break` would leak those initialized-node resources. The correction
adds the kernel's real `fallthrough;` annotation under `__KERNEL__`, preserving
the call sequence and the nonkernel preprocessed function. Patch 0003 changes
from `bd8ffc2f48de6f4ddcfceebd6295cb83b547cb360c50b34ce12d7a21b2077e8c`
to `b3a159ffc3c3dabad9788bcb3e84da93b89035b5a9acc038da7a058467206941`.
No warning is suppressed and no cleanup branch is removed.

The new strict host regression extracts the actual destructor and enum from
the serialized patch. It reproduces the original diagnostic, compiles/runs the
annotated function, checks unlaunch plus all six release calls for launched
nodes and just the releases for initialized nodes, and checks null/other states.
A separate preprocessing comparison checks the nonkernel code. These checks
use minimal dependency callbacks; they do not claim a kernel runtime result.
The complete four-patch series was also applied with `--whitespace=error-all`
to fresh exact ACK inputs after the generated KernelSU edits, and all 173 HDF
files were read back against the recorded bytes and hashes.

The next early HDF invocation uses GNU Make `-k` so independent compilation
units are attempted after an error. Its nonzero return still stops before the
full Image/modules build. A real GNU Make regression verifies both properties.
This gathers the remaining compiler diagnostics in one attempt without
weakening the build gate. A new native run is required; this failed run did not
produce an Image, complete module payload, executed UAPI test or VM evidence.

| Preserved diagnostics | Value |
| --- | --- |
| Artifact | `baseline-gate4-47769958295-not-a-rom` |
| Artifact ID | `16037464731` |
| Archive size | 107,028 bytes |
| GitHub-reported archive digest | `sha256:bf744d012abecab6777dd1bff134a17a78a9e1452eabda546a9ea127d26ec997` |
| Hosted expiry | `2026-12-21T07:21:50Z` |
| Ignored local copy | `local/builds/47769958295/` |

The artifact was downloaded once and all **16** listed `SHA256SUMS` entries
passed. The ZIP digest is GitHub's reported value; no separate ZIP was retained.
The retained `build/k618/gki-hdf-precompile.log` contains the exact compiler
output; `work/build-failures/47769958295-failed.log` preserves the failed-step
log. The module list is empty, consistent with stopping before a full build.

## 2026-12-07 — Complete HDF compile exposed declaration visibility and secure-C annotations

Native run
[47772689381](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47772689381)
used commit `335b7ecc97ab3cfcc5c76bdd04b56602072a5c95` and HDF digest
`b3a159ffc3c3dabad9788bcb3e84da93b89035b5a9acc038da7a058467206941`.
It was created at `2026-12-07T07:32:52Z` and reached terminal failure at
`2026-12-07T07:45:09Z`. Hosted validation ran 127 tests with one offline-cache
skip and no failures. Bootstrap and native patch application passed. The `-k` early target
attempted all 77 selected HDF compilation units, retaining the independent
errors instead of stopping at the first file. The prior destructor diagnostic
did not recur.

The compiler reported seven missing prior prototypes across five units:

| Unit | Existing API declarations that were not included |
| --- | --- |
| `framework/core/manager/src/devsvc_manager_ext.c` | `DevSvcManagerExtCreate`, `DevSvcManagerExtRelease` |
| `framework/core/shared/src/service_status.c` | `ServiceStatusMarshalling`, `ServiceStatusUnMarshalling` |
| `framework/core/common/src/buildin_config_entry.c` | `HdfGetHcsRootNode` |
| `khdf/osal/src/osal_deal_log_format.c` | `deal_format` |
| `khdf/manager/src/devmgr_pm_reg.c` | `DevMgrPmRegister` |

The correction includes each existing owning header. In addition,
`DevSvcManagerExtRelease`'s definition took `struct IDevSvcManager *` while
both its public declaration and `HdfObjectCreator.Release` required
`struct HdfObject *`. Its definition now matches that existing object API and
passes `&instance->super.super` to the base manager's typed release routine.
The nested first members are the extension, `DevSvcManager`, `IDevSvcManager`
and `HdfObject`. The release order is unchanged; the public callback is not
made static or given a conflicting new declaration.

The same attempt also reported two `-Wimplicit-fallthrough` errors in secure-C
`input.inl`, at the original lines 1909 and 1974. The character conversion
intentionally sets its default width before sharing string parsing; pointer
conversion intentionally sets integer width before sharing numeric parsing.
Both paths now have real `fallthrough;` annotations under
`SECUREC_IN_KERNEL`. No `break`, numeric/string operation, or nonkernel token
is changed. The resulting patch-0003 digest is
`0960dd911c7511d67f36e79258b73cccb88598b49f0d609eb418e3843f01898e`.

The host source audit now follows project include reachability rather than
accepting a prototype in any unrelated imported header. Strict host checks
compile the complete real manager extension and service-status/config getter
units with the actual project headers. The complete real secure-input source
also compiles in its kernel profile with strict fall-through diagnostics;
minimal standard-C declarations supply host types/macros, not Linux runtime
behavior. Negative inputs reproduce the original manager and input errors,
and preprocessing verifies the unchanged nonkernel secure-input source.
These regressions are separate from the required next real kernel build.
All four patches again apply to fresh exact ACK inputs after KernelSU edits
with `--whitespace=error-all`; all 173 HDF file hashes are read back.

Artifact `baseline-gate4-47772689381-not-a-rom`, ID `16039985995`, is 108,575
bytes with GitHub-reported ZIP digest
`sha256:a8e994ae172756319a3a5b83fc57a0465b6f17a0be7ea169f2f13b3d3af7a762`.
It expires `2026-12-21T07:45:02Z`. The artifact was downloaded once to
`local/builds/47772689381/`, and all 16 listed `SHA256SUMS` entries passed.
There is no separately retained ZIP, Image, completed module payload, executed
UAPI test or VM result. The failed-step log is retained at
`work/build-failures/47772689381-failed.log`.

## 2026-12-07 — Audio preflight rejected valid mixed-case Kconfig data

Audio run
[47769962776](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47769962776)
used `7e6079b03f34e6e0cc00949f60241be33b5118d2`, was created at
`2026-12-07T07:12:33Z`, and reached terminal failure at
`2026-12-07T07:52:22Z`. Its vendor expansion completed successfully, including
the newly enabled haptics module. The subsequent audio stage stopped before
invoking make:

```text
ERROR: Invalid configuration data at line 8434: CONFIG_FONT_8x16=y
```

The parser incorrectly restricted Kconfig names to uppercase. The retained
complete GKI configuration also contains the valid signed integer
`CONFIG_PANIC_TIMEOUT=-1`. The correction accepts ASCII mixed-case identifiers
and signed decimal integers, preserving data-only parsing, duplicate rejection,
quoted-string handling and rejection of shell statements/substitutions. The
autoconf consistency reader uses the same identifier alphabet. The full retained
configuration, SHA-256
`90aa73d618a4f3a2723950c2704561111e01767c86a42131b8d250bc880f87f5`, now
parses all 6,964 assignments, and the newly retained actual generated autoconf
agrees. Focused regressions cover the real font spelling, negative timeout,
duplicate mixed-case keys, stale autoconf and malformed commands. No kernel
configuration or audio driver C source is changed by this correction.

`build/tapas-audio-report.json` records `status=preparation-failed`,
`build_exit_code=null`, no partial modules and all 25 required audio outputs
uncompiled. Mixer patches remain inactive. The successful vendor step alone
is not a successful audio run or a full-baseline result.

Artifact `baseline-audio-47769962776-not-a-rom`, ID `16040280685`, is
121,994,000 bytes with GitHub-reported ZIP digest
`sha256:da18062cf9b3f77ade1f56742f21dcea85c1fe1de1a53e84f2798fb0216e9b9a`.
It expires `2026-12-21T07:52:10Z`. It was downloaded once to
`local/builds/47769962776/`; all **41** listed `SHA256SUMS` entries passed.
The retained archive contains the actual haptics module; its 229,704 bytes,
SHA-256 `ac7629a216800e7a4d83dcc27307d8eed3199bd202d57fb36a30aaabcea8ea73`,
ELF64 little-endian AArch64 relocatable type, exact identity/compatible and
matching kernel release were independently checked against the build receipt.
This is module compiler evidence only. No GPIO operation, haptics service,
module load or phone result was obtained.

## 2026-12-07 — GCC diagnosed the inactive PM candidate's short default nonce

Native run
[47775815633](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47775815633)
used commit `7689048c55ec71cc2dc222daf8664dc3d65bd9ba` and stopped at hosted
validation, with terminal update `2026-12-07T07:59:02Z`. The test runner reported
135 tests, one setup error and one offline-cache skip; the six PM tests could
not run because their host fixture did not compile. GCC reported:

```text
hdf-pm-selftest.c:249:25: error: 'memcmp' specified bound 32 exceeds source size 26 [-Werror=stringop-overread]
```

The deliberately invalid default compile nonce is shorter than 32 bytes.
An earlier runtime admission check rejects it, but GCC still correctly flagged
the fixed-length comparison against the short literal. The candidate now
checks the marker's exact length and newline, terminates its 32-byte nonce
portion, and compares terminated strings. The invalid default still refuses
admission before any power write. No warning is suppressed, and the candidate
remains inactive. Local parser/serialization/refusal tests pass again; the
next hosted run must establish GCC success. Patch-0003 digest `0960dd91…`
is unchanged by this test-candidate correction, and this failed job did not
bootstrap sources or compile a kernel.

Artifact `baseline-gate4-47775815633-not-a-rom`, ID `16040717295`, is 7,228
bytes with GitHub-reported ZIP digest
`sha256:5e1411189e1d6aad80fd1fd9bc57ec96478f3548e0cbc88f740311bb831b34e4`.
It expires `2026-12-21T07:58:57Z`, was downloaded once to
`local/builds/47775815633/`, and all four listed checksums passed. It contains
only host/workspace/scope diagnostics and an empty module list.

## 2026-12-07 — Native HDF compile passed; first VM exposed a Binderfs assumption

Source run [47777240874](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47777240874)
at `41142594abbefaba3aa2e9a47c0549849b0a3213` reached success at
`2026-12-07T08:32:22Z`. Hosted validation ran 142 tests with one offline-cache
skip and no failures. The early real Kbuild target compiled all 77 HDF C units,
then the complete first-stage kernel build and exported-UAPI layout test passed.
The four-patch stack digest is
`203f8f5611b59bb6700c6230507a9619cc3fb40c7b452db581eb1e869b2046af`;
HDF patch 0003 is `0960dd911c7511d67f36e79258b73cccb88598b49f0d609eb418e3843f01898e`.
The resulting ARM64 Image has 44,583,424 bytes and SHA-256
`8c5239e0783cdc2a7e946564895ef80f1a7ae3316cc40e35131ecd97fb1d2c33`.
Its final config digest is
`52c3763e1174f5398aeedd6ff97fa38910422b067a175f9ae6fd6f15fcc03bde`.
The structured compile-only record is `provenance/native-kernel-47777240874.json`.

Artifact `baseline-gate4-47777240874-not-a-rom`, ID `16042133182`, is
95,966,050 bytes with GitHub-reported ZIP digest
`sha256:70291eb84494d2ff9745bb633fe8b3ebf705c1703d72519bed719da7fe12cd4c`.
It expires `2026-12-21T08:32:13Z`, was downloaded once to
`local/builds/47777240874/`, and all **1,046** checksums passed. The actual VM
workflow's source-selection and candidate-verification scripts also passed
against these local files. Native SoC/peripheral modules were not rebuilt by
this first-stage scope.

The first VM dispatch was rejected with HTTP 422 because `runner.temp` was
used in job-level environment expressions. Commit `a16facb` moved directory
selection into a shell step, with a regression executing that exact step.
Actual VM run [47783328294](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47783328294)
then passed source admission and static AArch64 guest compilation. Its console
shows the real kernel reaching `/init` after registering HDF's `dev_mgr`,
`hdf_kevent`, `devsvc_mgr` and power task queue. Guest initialization failed:

```text
operation=/sys/class/misc/binder/dev errno=2
```

The unchanged kernel enables Binderfs. Exact ACK `binder.c` suppresses static
misc Binder registration in that mode, while `binderfs_fill_super()` creates
the configured device names when mounted. The harness now selects its backend
from the real config and mounts/validates Binderfs before aliasing its real
inode. It does not change the Image or copy a Binderfs device number into a
tmpfs device. See `native-vm.md` for source behavior and host-fixture limits.
This correction needs a new VM result; neither interface child ran in the first
attempt. QEMU's orderly zero exit did not turn its explicit guest FAIL into PASS.

The failed VM artifact, ID `16043737240`, is 22,022,600 bytes with GitHub-reported
ZIP digest `sha256:84d642ac1ab952c2fc7cb89498d3bbbc0c5799f46b27de16a96415c413d707b2`;
expiry is `2026-12-21T08:46:04Z`. It was downloaded once to
`local/builds/47783328294/`. All ten prepared bundle hashes, the preparation
receipt and the 21,270-byte console hash were independently verified against
its result. Console SHA-256 is
`9a3ea9fcbaebd735b4c240f0908de7737b51cfc61c61407ff9f5c26ac9ba4a73`.

## 2026-12-07 — Audio export rejected the already-excluded OEM link

Run [47777247285](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47777247285),
also at `41142594…`, passed vendor compilation and reached terminal failure at
`2026-12-07T08:32:26Z`. Audio preparation reported
`Unsupported/unsafe audio Git entry: oplus` before invoking make.
The exact pinned subtree contains a mode-120000 link with 27 target bytes
`../../../oplus/kernel/audio`, blob `7376bd1c65c0da378ef8caacbbafdc093fa05a13`.
This is the OEM feature already excluded by four recorded scope edits.

Commit `205f43c` verifies and records that exact pinned entry, omits it without
following/materializing it, and continues rejecting changed/additional links,
gitlinks and unsafe/duplicate entries. An actual export verified all 418 regular
blobs from tree `3c8d0b48924443b53c15195677b6907a263c10d9`; all four scope
anchors and exact 25-module selection passed. No selected Kbuild enters the
omitted tree; remaining conditional source includes depend on options absent
from the same-run GKI/SoC and selected Bengal config. This is source preparation,
not an audio compiler or runtime result. One fresh audio run, `47783780352`,
was dispatched at that corrected commit; mixer candidates remain inactive.

Artifact `baseline-audio-47777247285-not-a-rom`, ID `16042656465`, is
121,985,904 bytes with GitHub-reported ZIP digest
`sha256:be9c1b6a4642fff4592941caf8bee3d62c24bd5b936068df5a8374570643a3ee`.
It expires `2026-12-21T08:32:13Z`, was downloaded once to
`local/builds/47777247285/`, and all 41 listed checksums passed. Its audio
report has `build_exit_code=null` and no partial module paths.
