# Public vendor expansion failure and recovery

This records the failed Android baseline expansion, separately from the native
Harmony interface work. It does not establish HarmonyOS 7 boot, target-device
driver operation, or complete vendor module coverage. No phone write occurred.

## Authoritative run and retained artifact

| Item | Observed value |
| --- | --- |
| Workflow run | [47667020276](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47667020276) |
| Job | [146137228007, baseline](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47667020276/job/146137228007) |
| Project commit | `46d23a6262774554636c47b1d941d7ca44941045` |
| Requested scope | `full`; `native_abi_candidate: false` |
| Integration source | `1f827a7e2a48521534a1e8eccf115a56d91b0246` |
| ACK base | `ff4a6c3bb0f471a9dd186293a47b62c83829b97d`, Linux 6.18.32 |
| Created / job completed | `2026-12-06T15:27:23Z` / `2026-12-06T16:00:47Z` |
| First failing step | `Build public vendor module expansion (includes Gate 4)` |
| Failing step interval | `2026-12-06T15:55:19Z`–`2026-12-06T15:59:39Z` |
| Artifact | `baseline-full-47667020276-not-a-rom` |
| Artifact ID | `15996930186` |
| Archive size | 119,163,262 bytes |
| GitHub-reported archive digest | `sha256:e4357f432b90b923fc54ea7b79077e77847d6b4c7ac4968bf42c3ccf8809a166` |
| Hosted artifact expiry | `2026-12-20T16:00:38Z` |
| Ignored local copy | `local/builds/47667020276/` |

The artifact was downloaded once into the previously empty local directory.
`sha256sum -c SHA256SUMS` verified **all 31 listed files**. The archive digest
above is GitHub's reported value; the retained local download was extracted by
`gh run download`, so this record does not claim a separately computed ZIP
digest. Raw run output is retained in ignored
`work/vendor-recovery/47667020276-failed.log`.

## Successful scope before the failure

The earlier `Build display and KGSL baseline (includes Gate 4)` step completed
successfully at `2026-12-06T15:55:19Z`. Its media receipt has `exit_code: 0`, and
`tapas-media-report.json` says `media-source-compile-1: passed`, `flashable: false`.

The vendor step then reset and rebuilt its own Gate 4 prerequisites. Its log
records successful builds of 33/33 initial modules and 100/100 first-stage
modules. The retained first-stage report accounts for 86 stock requirements as
77 module entries, three built-in policies, two replacements and four optional
omissions, with no missing entries. The DT binding audit passed 33/33 checks.
Those are the recorded Gate 4 policies, not 86 verified physical drivers.

The run retained a 44,321,280-byte ARM64 Image with kernel release
`6.18.32-4k-gff4a6c3bb0f4-dirty`, earlier module payloads, and diagnostics. The
public expansion subsequently failed, and the strict final full-baseline audit
was skipped. An Image or uploaded module archive does not change that result.

## Exact terminal compiler failure

`build/k618/soc-build.log` contains three fatal diagnostics, all in the same
source file:

```text
drivers/power/supply/qti_battery_charger.c:657:5: error: redefinition of 'register_hboost_event_notifier'
.../k618/soc/include/linux/soc/qcom/battery_charger.h:34:19: note: previous definition is here
drivers/power/supply/qti_battery_charger.c:663:5: error: redefinition of 'unregister_hboost_event_notifier'
.../k618/soc/include/linux/soc/qcom/battery_charger.h:39:19: note: previous definition is here
drivers/power/supply/qti_battery_charger.c:911:5: error: redefinition of 'qti_battery_charger_get_prop'
.../k618/soc/include/linux/soc/qcom/battery_charger.h:28:1: note: previous definition is here
```

The compiler diagnostic paths resolve under
`/home/runner/work/_temp/hmos7-tapas-47667020276/`. The compiler bin directory
selected by the pinned build environment is
`k618/ws/prebuilts/clang/host/linux-x86/clang-r584948c/bin` below that root.
The log establishes a real C compilation failure, not a missing compiler or
libclang path. The earlier Rust availability check completed, and the kernel
build produced its Image. `soc-errors.txt` intentionally contains only the
first error for each affected file, so it lists one diagnostic while the full
make log contains all three.

The terminal make result is `exit 2`, with zero newly completed `.ko` files out
of 184 selected expansion outputs. Many source objects and intermediate module
objects compiled, but make did not reach a successful module result. The
coverage report records 39 discovered outputs, 23 covered stock entries and
215 missing entries out of 238 stock entries. These missing counts are an
incomplete output audit following the compile failure, not proof that all 215
driver sources are unavailable.

## Source-backed cause

The fixed public soc input is
`OnePlusOSS/android_kernel_oneplus_sm8850` commit
`fc30e54174d254ff7f33622a9278e4435f6718d2`, followed by the integration's
`patches/soc-sm8550.patch`, producing pinned tree
`3ddaf72a978d520b5ce6aa5e25d5a21d13f9787f`. The integration then applies its
normal 6.18 transformations.

1. `kernel-6.18/k618_sm6225_overrides.bzl` explicitly overrides
   `CONFIG_QTI_BATTERY_CHARGER` to `n` for the initial target gate.
2. `scripts/vendor-modules.sh` selects registry entries for the broader stock
   `vendor_dlkm` list, which includes `qti_battery_charger.ko`.
3. `k618_soc_kbuild.py` warns that an explicitly requested module's option is
   disabled but still adds that module to its chosen set. Its generated header
   skips options whose evaluated value is `n`. This is why the expansion can
   compile real charger C while its API header sees the disabled option.
4. `include/linux/soc/qcom/battery_charger.h` uses
   `#if IS_ENABLED(CONFIG_QTI_BATTERY_CHARGER)`. The disabled branch defines the
   three inline error-returning functions; the enabled branch declares the
   corresponding external functions. The real driver defines all three, which
   produces the observed collisions when the disabled branch is selected.

The header is unchanged by the integration patch. Its retrieved pinned-source
SHA-256 is
`a5655726741245013d896baca61cda84d7d88f3f68c88f4043b9c3aac037b5b4`.
Reconstructing the charger's actual source with the integration patch and its
normal `k618_fix618.py` pass reproduces function definitions at exactly lines
657, 663 and 911. That reconstructed C file's SHA-256 is
`33312677a37a5f0709fc245fcb6a0d71cea7c483af0c4e0f16c20a0f9bcdfba0`.
The scratch receipts are `work/vendor-recovery/source-receipt.json` and
`work/vendor-recovery/patched-source-receipt.json`.

## Generated recovery overlay

Keep the initial Gate 4 settings and add a final, vendor-expansion-only config
dict setting `CONFIG_QTI_BATTERY_CHARGER=m`. Copy it into `soc/configs/` after
Gate 4 has finished its reset/import steps, and append its name after all
existing config fragments in the expansion invocation. Preserve the real
charger source, the external declarations and all diagnostics. Do not remove
the driver, weaken the final coverage audit, or change header stubs to report
success.

`tools/kernel_stack.py::prepare_overlay` now applies this correction in both
baseline and native build overlays. It generates
`kernel-6.18/k618_hmos7_vendor_expansion.bzl` and patches only the copied
`scripts/vendor-modules.sh`. Both files are covered by `.hmos-overlay.json`
digests and reuse rejects modifications. The helper's digest is part of the
overlay identity, so earlier generated overlays are not reused. The pinned
submodule remains unchanged. The original scratch candidate is retained at
`work/vendor-recovery/vendor-config-candidate.patch` for the diagnosis record.

The actual integration config parser confirms that the late dict changes only
`CONFIG_QTI_BATTERY_CHARGER`, from `n` to `m`; its declared Kconfig prerequisite
`CONFIG_QTI_PMIC_GLINK` is already requested as `m`. A preprocessing probe using
the exact vendor header and ACK's pinned `include/linux/kconfig.h` confirms
three inline definitions with the option disabled and external declarations
with the module option enabled. Both preprocessing invocations completed with
exit zero. Bash syntax validation passed for the candidate script. Results are
in `work/vendor-recovery/candidate-checks.json`.

The committed regression executes the actual generated expansion script against
a disposable fixture whose prerequisite deletes and recreates `soc/configs`.
It passes the resulting invocation through the unchanged integration config
parser with power extras both enabled and disabled, requiring that only the
charger option changes to `m` and that PMIC GLINK remains `m`. It also checks
the upstream script remains unchanged and rejects tampering with either
generated file. These checks do not invoke a kernel compiler.

These are config-merge, preprocessor and shell checks, not a kernel or charger
compile. The probe's minimal include fixtures remain exclusively in ignored
scratch space and are never kernel inputs. A fresh workflow run must confirm
that Kconfig retains the module option, the generated vendor header defines
`CONFIG_QTI_BATTERY_CHARGER_MODULE`, the real charger compiles, all remaining
expansion work finishes, and the strict final full-baseline audit passes.

The failed run also reported 13 other explicitly selected modules whose
configuration options evaluated to disabled. This candidate addresses the
observed fatal collision only. Each later problem must be reviewed against its
own source and dependency evidence; enabling every disabled option without
that review is not justified. The completed failed run has not been replayed.

## Corrected build: compilation passed, coverage remains incomplete

Run [47759755122](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47759755122)
at commit `c123c19ae76fb4f53b7f342f820c95823bd4ba78` completed on
`2026-12-07T06:28:05Z`. Both `Build display and KGSL baseline (includes Gate 4)`
and `Build public vendor module expansion (includes Gate 4)` passed. The late
charger config correction therefore has actual compiler evidence, beyond the
earlier fixture checks. The retained make log reaches
`LD [M] qti_battery_charger.ko` and `BTF [M] qti_battery_charger.ko`.

The archived `k618/soc/qti_battery_charger.ko` is a real 551,944-byte,
little-endian ELF64 AArch64 module, SHA-256
`6ec838334c5374722827321376dffcc2f4155b4fcd8122eb3f9515e92324fcd6`.
Its bytes were inspected inside the verified archive without loading it. The
compiler still emits warnings in that driver. Compilation does not establish
charger operation, charging safety, firmware protocol compatibility or the
HarmonyOS power HDI bridge.

The strict final audit **failed** with:

```text
ERROR: Final module coverage is incomplete: 95
```

The vendor step's own report scans kernel/SoC outputs and records 141 covered
stock entries and 97 missing out of 238. The final audit also scans the retained
media output root; its recomputed deficit is 95. These are stock module-entry
coverage counts, not counts of working or broken physical devices. The missing
entries still need source-backed classification and implementation; neither
the coverage policy nor the driver requirements were reduced to make this run
pass.

The first-stage report has zero missing entries under its existing policy, and
the DT binding audit passes 33 checks. The run retained 394 module **paths**
across its output trees, including duplicates, plus a 44,321,280-byte Image
with SHA-256
`26061d9998d0804d17173b8487a18532d41afedb8c34ac1feea6c50aba507ec1`.
The release is `6.18.32-4k-gff4a6c3bb0f4-dirty`. The final audit stops at module
coverage before its all-module architecture/vermagic loop, so this run does
not establish that later audit stage either.

Artifact `baseline-full-47759755122-not-a-rom`, ID `16034923227`, is
146,108,899 bytes. GitHub reports archive digest
`sha256:0a91daf0b6938fcd3653b7b28349d0fc9a26fe5d4a0a94756261c53b75fda632`
and expiry `2026-12-21T06:27:57Z`. It was downloaded once into ignored
`local/builds/47759755122/`; all **34** listed `SHA256SUMS` entries passed.
The full ZIP was not separately retained/hashed. The failed-step log is
`work/build-failures/47759755122-failed.log`.

This is the unpatched Android baseline scope. It establishes neither the
native HDF/IPC candidate build nor HarmonyOS 7 boot, hardware support or a
flashable ROM. The separate native attempt must pass with its own exact
Image, config, native stack and rebuilt modules.
