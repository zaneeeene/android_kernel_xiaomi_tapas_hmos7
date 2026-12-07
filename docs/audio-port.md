# Scoped Qualcomm Bengal audio compiler route

The `tools/audio_build.py` route attempts the real public Khaje/Bengal audio
source against a previously compiled ACK 6.18 GKI and the current SoC modules.
The first verified audio C compile, run `47783780352` at commit `205f43c`,
failed with real Linux 6.18 API diagnostics and produced no audio modules.
Its preceding vendor build passed. The failed attempt used the pinned export
and four OEM-scope exclusions only; it predates the selected source ports.
`provenance/audio-kernel-47783780352.json` records the source, inputs, artifact
and compiler-log hashes. Audio remains **compile incomplete and runtime
unverified**. No audio output is credited toward the missing-module ledger.

This scope is the 25 Qualcomm audio names identified in
`docs/vendor-coverage-gaps.md`. The separate `fs1815_dlkm.ko`,
`aw87xxx_dlkm.ko` and `sipa_dlkm.ko` amplifier source/variant gaps remain open.
HarmonyOS 7 runtime, the native audio service/HDI, firmware interaction,
board-specific mixer routing and physical codec/amplifier operation remain
unverified even if the module compile gate eventually passes.

## Inputs and invocation

Use the existing resource-limited kernel build boundary on an x86-64 Linux
builder. First run the pinned source bootstrap and the existing Gate 4 or
public-vendor compile so these actual generated inputs exist:

- `k618/ws/common` at ACK
  `ff4a6c3bb0f471a9dd186293a47b62c83829b97d`;
- `k618/src/oplus-modules` at
  `c984ff8cfa146433289d8a3f26bd10bdc4192cf8`;
- the SoC HEAD tree recorded by the pinned bootstrap specification;
- `k618/out-gki/.config`, matching generated `autoconf.h`, compiled
  `Module.symvers`, `System.map` and `include/config/kernel.release`;
- `k618/soc-kconfig/.config`, its matching canonical
  `soc/gen/autoconf_vendor.h`, actual SoC `Module.symvers`, `Kbuild` and
  `gen/modules.json`;
- the pinned `clang-r584948c` toolchain checkout and executables;
- both current PDR source receipts and exact C/header postimages, plus their
  built `pdr_interface.ko` modules and five matching GPL export/CRC entries
  (including `pdr_add_service_lookup`) in each actual `Module.symvers`.

The public local sequence is:

```sh
python3 tools/hmos.py kernel bootstrap --build-root "$BUILD_ROOT"
python3 tools/hmos.py kernel vendor-modules --build-root "$BUILD_ROOT"
python3 tools/hmos.py kernel audio --build-root "$BUILD_ROOT"
```

The `audio` action reuses the prepared vendor/GKI outputs; run
`vendor-modules` first. Use `--native-abi` consistently on both compile
actions when testing the NEXT/HDF candidate. On the hosted manual kernel
workflow, `scope=audio` runs vendor modules (including Gate 4 and haptics)
then audio; `scope=full` adds audio after its existing media/vendor stages
and before final strict coverage. Both retain the diagnostic artifacts on
failure. The generated integration overlay includes a hash-checked copy of
the audio tool and a generated `tapas-audio.sh` action. Its invocation passes
through the existing cgroup resource verifier.

The internal command used by that resource-limited action is:

```sh
python3 /path/to/this/repository/tools/audio_build.py run \
  --build-root "$BUILD_ROOT" \
  --integration /path/to/this/repository/kernel/sm6225 \
  --jobs "${JOBS:-4}"
```

`--integration` identifies the pristine pinned upstream submodule at
`1f827a7e2a48521534a1e8eccf115a56d91b0246`; it is not the generated overlay.
The command requires `K618_LIMITS_VERIFIED=1`, supplied by the existing
resource verifier. The audio stage does not run/reset Gate 4, change the
source submodule, write the phone, fetch firmware or enable other techpacks.
Jobs are restricted to one through four.

## Source and target selection

Every attempt creates a fresh directory at
`$BUILD_ROOT/k618/audio-attempts/attempt-*`. It exports **only** the immutable
`vendor/qcom/opensource/audio-kernel` Git subtree at the pinned OPlus commit.
Previous display/graphics runs may have adapted the bootstrap worktree; their
working files and old `.ko`, `.cmd` or `Module.symvers` files are never used as
audio source or output. Every exported regular file is checked against its
Git blob ID. The source receipt retains the subtree ID, archive SHA-256 and
the SHA-256 of every exported source file. The pinned tree also contains one
OEM-only `oplus` symlink (Git mode `120000`, blob
`7376bd1c65c0da378ef8caacbbafdc093fa05a13`, 27 target bytes
`../../../oplus/kernel/audio`). It points outside the Qualcomm source subtree.
The exporter verifies that exact mode, blob and payload at the pinned commit
and subtree, checks the archive link matches, and records it under
`excluded_entries` with its target, hashes and exclusion reason. It never
creates or follows the link. The four existing scope edits remove its Kbuild
and configuration consumers before compilation. Changed or additional links,
gitlinks, unexpected directories and duplicate/unsafe archive entries fail
closed; a working checkout's external OPlus tree is never substituted.

The real external Kbuild command uses `MODNAME=audio_dlkm`,
`CONFIG_ARCH_KHAJE=y` and `AUDIO_ROOT` pointing to that fresh source tree.
Nonempty `MODNAME` is necessary: these descriptors otherwise select their
in-kernel, old-path branch. Each required Kbuild must contain the actual
Khaje branch selecting `config/bengalauto.conf`. The original Bengal Make
fragment and C header are checked by SHA-256 before changes. The parser reads
configuration as data; it never evaluates shell or Make expressions.

The gate checks these exact module declarations with their actual Bengal
selectors, including `CONFIG_SND_SOC_BENGAL`,
`CONFIG_SOUNDWIRE_MSTR_CTRL` and `CONFIG_WCD9XXX_CODEC_CORE_V2`. A first text
hit for another platform's declaration is insufficient.

| Group | Exact required output basenames |
| --- | --- |
| DSP and IPC (9) | `q6_notifier_dlkm.ko`, `spf_core_dlkm.ko`, `audpkt_ion_dlkm.ko`, `gpr_dlkm.ko`, `audio_pkt_dlkm.ko`, `q6_dlkm.ko`, `adsp_loader_dlkm.ko`, `audio_prm_dlkm.ko`, `q6_pdr_dlkm.ko` |
| Pins, SoundWire and event core (4) | `pinctrl_lpi_dlkm.ko`, `swr_dlkm.ko`, `swr_ctrl_dlkm.ko`, `snd_event_dlkm.ko` |
| Codec core and Bengal machine (5) | `wcd_core_dlkm.ko`, `mbhc_dlkm.ko`, `wcd9xxx_dlkm.ko`, `stub_dlkm.ko`, `machine_dlkm.ko` |
| Bolero and macro blocks (4) | `bolero_cdc_dlkm.ko`, `va_macro_dlkm.ko`, `tx_macro_dlkm.ko`, `rx_macro_dlkm.ko` |
| Analog amp and WCD937x (3) | `wsa881x_analog_dlkm.ko`, `wcd937x_dlkm.ko`, `wcd937x_slave_dlkm.ko` |

`stub_dlkm` is the actual Qualcomm `msm_stub.o` codec declaration in the
pinned source. Its existing name does not authorize a new placeholder driver.
The unmodified Bengal selection may also build support modules. Those must
also pass ELF/identity/dependency validation; the route does not rename
outputs or narrow away required ones.

## Compatibility boundary and unresolved APIs

The scoped route deliberately does not run `k618_tp.sh`,
`k618_tp_fix.py` or the generic `k618_fix618.py` sweeps. The first wrapper's
`tp-autoconf.h` combines configuration with broad compatibility functions;
applying it without an audio review could make compilation hide changed
hardware behavior. Instead the route reconstructs a **config-only** header
from the current evaluated SoC/GKI configuration. It excludes inherited
non-Khaje architecture selectors and OPlus-only options and records the
omissions. It injects no functions, always-success returns, invented kernel
symbols, `SOC_SINGLE_MULTI_EXT` implementation or IOMMU-presence result.

Four exact scope edits are taken from the already pinned integration:
remove the unconditional OPlus Kbuild subtree, remove the OPlus Bengal
configuration include and remove the two places that force
`OPLUS_ARCH_EXTENDS`/headset extensions on. These exclude another device's
OEM extensions. Each edit requires exactly one original anchor and records
the before/after file hashes. No API signature, DSP ownership operation,
codec interrupt behavior or mixer data layout is changed by these four
scope exclusions. Reviewed API and mixer changes follow separately.

The build now reads `patches/audio/active-series.json` after those exclusions.
It checks source/target pins, each selected patch checksum and every affected
file before application. It applies the patches with strict whitespace checks
in an explicit isolated Git worktree context, then compares the complete
source inventory against the expected final hashes. This readback rejects a
silent no-op or an unlisted source change. The temporary Git metadata stays
outside the audio source. The overlay includes and hashes the exact manifest
and selected patches; changed inputs invalidate overlay reuse. Each attempt
records its applied selection under `source_port`. These are source checks,
not substitutes for a successful compiler and modpost result.

The prior integration adaptations were inspected, but they are not proof
that an equivalent 6.18 audio interface exists. In particular:

- VA and TX macro sources use `struct soc_multi_mixer_control`; WCD937x
  controls also access that downstream type. The generic force header
  aliases it to `soc_mixer_control`, while its `SOC_SINGLE_MULTI_EXT`
  initializer discards `xcount`. Those changes need a real mixer layout and
  value-count review rather than a compilation-only alias.
- WCD937x declares `.mask_writeonly` and `.type_base` in its interrupt chip.
  The prior script deletes those members. Their register/interrupt semantics
  remain a port requirement; this route preserves the source so compiler
  diagnostics expose the interface mismatch.
- The prior wrapper changes SoundWire modalias handling. Selected patch 0006
  instead uses the reviewed ACK alias API, preserves its zero/negative return
  contract and const callback types, and has bounded host regression evidence.
  Full SoundWire/Kbuild and hardware validation remain pending.
- DSP `hyp_assign_phys` must map to the real SCM memory ownership operation
  with validated source/destination VMIDs and permissions. No stub or
  unconditional success is supplied.
- The broad wrapper also defines `iommu_present(bus)` as true. This route
  never injects that result. Its source-token audit records any occurrence
  without pretending that token presence proves compiler reachability.

Every attempt writes the location/count observations for those tokens into
the result receipt, explicitly marked as static source observations. Other
5.15-to-6.18 changes, including platform remove callbacks, ASoC interfaces,
namespace imports and timer/DMA-buffer/thermal interfaces, can still fail
compilation. Run `47783780352` exposed real GPR, LPASS pinctrl, ASoC runtime, string-copy,
platform callback and PDR lookup errors. Six audio source patches and the
separate two-provider PDR extension are now selected from those diagnostics.
The full compiler log
is retained and the action remains failed whenever an error remains.

## Compile and acceptance gate

One real `make -C common O=out-gki M=<fresh-audio> modules` invocation builds
the whole audio family and runs global modpost. It uses only the current
SoC `Module.symvers` as an extra symbol file; the compiled GKI symbol file
is consumed by Kbuild. It does not import stale `tp-log/*.symvers` files.
The child environment drops inherited `MAKEFLAGS`, `KCFLAGS` and other
compiler/symbol overrides. It keeps the stable `gendwarfksyms` mode used by
the GKI/SoC build. No warning suppression is added.

`KBUILD_MODPOST_WARN` is explicitly **empty**. Setting it to `0` would
incorrectly enable warning-only behavior because Make treats a nonempty
value as true. A nonzero make result disqualifies all partial `.ko` files.
Even a zero result requires visible global `MODPOST`, no modpost warning or
error, nonempty fresh `Module.symvers`, and a `modules.order` matching all
actual outputs. Kernel config, generated headers, symbol files, SoC build
metadata, exported audio source and build-control hashes are checked again
after compilation. Both PDR source receipts/files, manifest/patches, helper
bytes and actual provider ELF metadata are included in these input hashes.
The bounded export check uses `tools/module_abi.py` and checks each provider
variant independently; it neither authenticates source-to-object causality
nor selects both alternative modules for simultaneous loading. Consumer-wide
CRC closure and real loader/runtime validation remain separate requirements.

All required outputs must be real ELF64 little-endian AArch64 relocatables
with their exact module identity, the current kernel release in vermagic,
and real dependency metadata. Dependencies must recursively resolve to
actual same-release GKI, SoC or audio modules. Conflicting byte identities
for a dependency fail closed. These checks supplement modpost; they do not
prove that the DSP firmware, board routing, codec hardware or HarmonyOS
native service can use the modules.

At the start of every attempt, the route clears its 25 known output
basenames in `k618/tpmods` plus previously published support names justified
by its own successful receipt, exact tool/source pins, dependency graph,
destination paths, sizes and byte hashes. It refuses changed/foreign support
outputs and symlinks/non-files before deleting any of them, and preserves
display, graphics and other module names. Thus
an old successful audio run cannot satisfy coverage after a failed attempt.
After every check passes, all resulting audio modules are retained at
`<attempt>/modules/`, and the 25 verified required names plus their
transitively required in-family support modules are staged and published
into `k618/tpmods`. Unneeded extra outputs are not published. Copy paths,
sizes and hashes are recorded in `published_modules`, with the support set
separately recorded in `published_support_modules`; removed stale paths are in
`cleared_previous_outputs`. A partial publication is cleaned if a copy or
rename fails. Partial compiler outputs are never published.

The parent integration must rerun the strict archive-backed
coverage/dependency audit before crediting any output. Support publication
does not claim additional hardware coverage. Missing or mismatched external
GKI/SoC dependencies still fail validation. No stock requirement is dropped.

## Retained results and host verification

`$BUILD_ROOT/tapas-audio-report.json` always records the latest attempted
stage after an attempt directory is created. Its exact copy at
`<attempt>/result.json` remains with that attempt. The receipt records input
and source identities, the 25 expected names, actual make exit code,
compiler log path/hash, static compatibility observations, partial output
paths on failure, and verified output/dependency hashes only on success.
`all_required_modules_compiled`, `harmonyos7_runtime_verified`,
`hdi_verified` and `flashable` remain false on every failed attempt; the
last three remain false on compile success as well.

Other retained files include `source.tar`, `source-inventory.json`,
`adapted-source-inventory.json`, `vendor-config.h`, `build.sh` and
`build.log`. Successful compilation is not claimed in this document.

The hosted collector also retains the actual attempt's `audio-kernel/Module.symvers`
and `modules.order`, and includes its fresh `.ko` files in the diagnostic module
archive even if a later validation step fails. This makes same-attempt offline
export/import CRC review possible. Archive presence alone never satisfies the
audio gate or the driver matrix. Build `47815297557` predates this retention
change; inspect its actual retained members before assuming these inputs exist.

Host validation commands are:

```sh
python3 tools/hmos.py check
python3 -B -m unittest discover -s tests -v
```

`tests/test_audio_build.py` executes the generated Bash with a fake Make
program to check exact arguments, log retention and nonzero-exit handling.
Its minimal synthetic ELF containers only test rejection/metadata parsing
and dependency traversal. They are explicitly fixtures, not compiled audio
modules or hardware evidence.
