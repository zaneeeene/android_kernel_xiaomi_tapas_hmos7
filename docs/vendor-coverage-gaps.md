# Full baseline vendor coverage gaps

Investigation date: 2026-12-07. The product requirement remains commercial
HarmonyOS 7 on Redmi Note 12 4G **tapas**, SM6225/Khaje, using the pinned Linux
6.18.32 integration. The project remains incomplete. This is a compiler and
public-artifact coverage investigation only. It establishes no HarmonyOS 7
boot, native HDI behavior, physical driver operation, secure-world compatibility,
charging safety, or flashable image.

## Evidence boundary and reproducible counts

Authoritative baseline run
[47759755122](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47759755122)
used project commit `c123c19ae76fb4f53b7f342f820c95823bd4ba78`, integration
`1f827a7e2a48521534a1e8eccf115a56d91b0246` and ACK
`ff4a6c3bb0f471a9dd186293a47b62c83829b97d`. The media and public-vendor compile
steps passed. The final strict audit failed with
`ERROR: Final module coverage is incomplete: 95`.

The existing acquisition record in [vendor-build-recovery.md](vendor-build-recovery.md)
records the artifact's single download and all 34 successful `SHA256SUMS`
checks. This investigation reused `local/builds/47759755122/`; it did not
redownload the artifact or replay a build. It did not inspect or alter the
separate native HDF/IPC run.

| Measurement | Count / result | Direct evidence |
| --- | --- | --- |
| Stock vendor load-list requirements | 238 ordered occurrences | `kernel/sm6225/provenance/tapas-vendor-dlkm-modules.load` |
| Vendor step's own covered / missing | 141 / 97 | `build/vendor-module-coverage.json` |
| Additional exact media outputs | 2 | `k618/tpmods/msm_drm.ko`, `k618/tpmods/msm_kgsl.ko` in module archive |
| Full-root covered / missing | 143 / 95 | Ordered report reconciled with exact archive paths; strict error agrees |
| Distinct missing module names | 94 | `stm_nfc_i2c.ko` occurs at positions 165 and 209 |
| Archived module paths | 394 | Archive members exactly match `module-names.txt` |
| Module paths by root | GKI 163; SoC 229; techpack 2 | Exact archive path inventory; these are paths, not unique drivers |
| Expansion terminal make | 184/184 outputs; no compiler errors | `vendor-modules.log` and `build/k618/soc-build.log` |
| Existing Gate 4 policy coverage | 86 requirements; zero missing | `build/gate4-coverage.json`: 77 module, 3 built-in-policy, 2 replacement, 4 optional |
| Gate 4 binding checks | 33/33 passed | `build/gate4-binding-audit.json` |
| Image | 44,321,280 bytes | SHA-256 `26061d9998d0804d17173b8487a18532d41afedb8c34ac1feea6c50aba507ec1` |

The expansion make's 184 outputs and the archive's 229 SoC paths describe
different scopes: the archive gathers outputs present after multiple build
stages. Neither number is the stock-entry coverage count. Gate 4's three
built-in policies and other existing exceptions are also **not** exemptions
for the 95 remaining full-vendor entries. The final audit stops at coverage
before its later all-module architecture/vermagic checks.

A separate read-only inspection after retrieval checked **all 394 archived
paths** directly. Every member is an ELF64 little-endian AArch64 `ET_REL`
object, with one `.modinfo` section whose `vermagic` release matches
`6.18.32-4k-gff4a6c3bb0f4-dirty`. The script checked the ELF section bounds and
exact archive/list equality without extracting or loading any module. Its
receipt is `work/baseline-module-audit/47759755122.json`; the inspected
`rebuilt-modules.tar.gz` SHA-256 is
`50e4d7dd8528e57ca8d2bdccc0ef77fdceb0d2478cb5c7234b9c1d6cf4f4b3d6`.
This closes that limited architecture/release observation only. The strict
full-baseline audit remains failed on 95 missing occurrences, and symbol CRC
closure, HarmonyOS ABI and physical operation remain unverified.

The scratch results are under `work/vendor-coverage-gaps/`:

- `archive-inventory.json`: all 394 paths and sizes, with exact inventory equality.
- `missing-reconciliation.json`: the two media-root corrections and all 95 final missing occurrences.
- `classification.json`: every missing occurrence, family, source disposition and exact object declarations.
- `oplus-exact-output-declarations.json`: source lines for 46 exact object outputs.
- `selected-dt-reference-nodes.json`: compatible/status observations in retained base DTB1 and DTBO45 individually.
- `source-receipts.json`, `oplus-descriptor-receipts.json`: pinned public source URLs, lengths and SHA-256 values.
- `classify.py`: reproducible local reconciliation and classification; no edits to source, maps or policies.

## What is and is not a coverage-report defect

The vendor step scans only `gki` and `soc` roots, so its 97-missing report
omits the two successfully built media modules. The strict audit in
`tools/hmos.py::current_coverage` already adds `techpack=k618/tpmods`; its 95
is correct for the retained outputs. This is a report-scope difference already
accounted for, not a reason to reduce the final audit further.

The load list contains the same `stm_nfc_i2c.ko` twice. Consequently one real
ST module could satisfy two stock occurrences after it is built. This explains
95 versus 94; it does not make either occurrence currently covered. The
ordered stock list remains intact.

No additional exact-name/path defect was found among the 95 entries. No new
alias or built-in equivalence was established. In particular:

| Tempting substitution | Contrary source / artifact evidence | Required disposition |
| --- | --- | --- |
| Generic `phy-qcom-ufs-qmp-v4.ko` to built Khaje PHY | MiCode pinned `drivers/phy/qualcomm/Makefile:10` declares generic, Khaje, Waipio and Kalama outputs separately | Keep missing; prove a real replacement or port generic source |
| `clk-rpm.ko` to built `clk-smd-rpm.ko` | MiCode clock Makefile lines 60–62 separately declares RPM, RPMH and SMD-RPM modules | Keep missing; matching the target Khaje SMD binding does not equate all legacy RPM drivers |
| `msm-tsens-driver.ko` to built `qcom_tsens.ko` | MiCode thermal Makefile lines 2–4 and 29–30 declares different configurations and source sets; selected reference base has `qcom,tsens24xx` | Keep legacy TSENS requirement; inspect/port its real source and exact compatible |
| `qcom_rpm.ko` to RPM-SMD or RPMH modules | Retained GKI says `# CONFIG_MFD_QCOM_RPM is not set`; names and protocols are distinct | No built-in or alias proof |
| Xiaomi Binder policy modules to built-in Binder | `CONFIG_ANDROID_BINDER_IPC=y` and `binder_init` establish core Binder only | The separate `binder_prio`, `binder_gki`, millet and memory-policy requirements remain open |
| Legacy PMIC charging modules to successful `qti_battery_charger.ko` or nopmi stack | Separate module names and source families; no pinned replacement rule | Preserve all four missing PMIC charger/gauge requirements |

The only current map's built-in policies are `sched-walt.ko`,
`regmap-spmi.ko` and `msm-poweroff.ko`; none appears in the 95 missing rows.
The archive contains only `.ko` members and no `modules.builtin` metadata.
A configuration `=y`, a related symbol, or a different module's presence would
still need exact implementation/binding evidence before becoming a reviewed
replacement. **Zero** of these 95 is confirmed as already built-in.

## Classification without reducing requirements

These groups classify the reason an output is absent. They do not assert that
all public source exists, all legacy outputs apply to a particular physical
unit, or any uninvoked target would already compile on 6.18.

| Classification | Missing occurrences | Finding |
| --- | --- | --- |
| `techpack_not_invoked` | 55 | Audio core 25; BT/FM 3; camera 1; IPA 6; RMNet 3; MMRM 2; SecureMSM 8; video 1; WLAN 6. The current media script selects only display and graphics. Forty-six have exact object-output declarations in inspected pinned OPlus descriptors. |
| `audio_variant_source_gap` | 3 | FS1815 source still needs a target match. AW87xxx/SIPA candidates exist outside the active OPlus sparse subtree; exact Xiaomi variant and output integration remain open. |
| `carried_source_not_invoked` | 4 | FastRPC, FPC fingerprint, Goodix fingerprint and haptics source are carried by the pinned integration, but no current baseline build route invokes their Kbuilds. |
| `explicitly_excluded` | 2 | WALT-private `hung_task_enh` and Xiaomi `mi_thermal_interface` are explicitly filtered. Exclusion leaves an unsatisfied requirement. |
| `touch_source_gap` | 4 | The OPlus `touch` target names a subtree absent from that full pinned source tree; supplemental pinned Xiaomi touch references are not bootstrap inputs. |
| `nfc_source_gap` | 3 | Two ST occurrences plus NXP; no selected NFC source/build route. Exact physical-unit applicability remains unresolved. |
| `xiaomi_policy_gap` | 9 | No output or active source-import route for the Xiaomi memory/Binder/millet modules; generic kernel facilities are not automatic replacements. |
| `legacy_platform_gap` | 15 | Legacy PHY, RPM, PMIC, TSENS, LED, diagnostic and debug/test modules require individual source/config/applicability work. |
| **Total** | **95** | **94 distinct names; no dropped requirements.** |

`TAPAS_OPLUS=1` changes the `REPOS` table in `k618_tp.sh`. The historical
Kalama table contains an IPA build row, but the OPlus/Khaje table does not.
Thus simply adding `ipa` to a media invocation would not select a valid row in
that mode. Likewise, OPlus audio's Khaje branch explicitly uses the Bengal
config; it is not interchangeable with Kalama audio. Future port batches must
add and validate real target-specific rows/configuration with dependency
symbols, then inspect actual outputs.

The fetched OPlus tree at `c984ff8cfa146433289d8a3f26bd10bdc4192cf8` has
19,393 entries and `truncated: false`. It has no
`vendor/qcom/opensource/touch-drivers/` subtree. It carries AW87xxx/SIPA
candidates under `vendor/oplus/kernel/audio/codecs/`, outside the bootstrap's
`vendor/qcom/opensource/audio-kernel/` scope. No `fs1815`-named source path
was found; this filename observation does not prove all suitable FourSemi
source is unavailable.

## Actual driver work versus unresolved applicability

Static target references corroborate missing hardware endpoints: base DTB1
contains `qcom,tsens24xx`, `qcom,coresight-hwevent`, FastRPC, IPA, QSEECom,
SMCInvoke and Bengal audio nodes. DTBO45 contains the exact vibrator
compatible with `status = "ok"`, WCD937x codec/slave nodes, and FourSemi /
AW87xxx / SIPA amplifier candidates. Those are substantive driver-port tasks,
not only metadata cleanup.

`selected-dt-reference-nodes.json` records each source blob SHA-256, node path,
compatible and local status. The DTB and overlay were read individually and
were not merged in this investigation. A missing local `status` property is
not a claim about the effective merged tree. The public stock reference does
not identify the user's physical unit or certify that all variant nodes are
active. In particular fingerprint/touch/amp variants, NFC, the generic UFS
PHY, old RPM/PMIC branches and diagnostic/test modules still need exact
applicability evidence. Current strict entries remain required while that is
unresolved; no omissions were added.

## First bounded public hardware port: haptics

After this retained-run inventory, the [scoped haptics route](haptics-port.md)
and [Qualcomm audio stage](audio-port.md) were implemented for subsequent
compile attempts. Their source/host checks do not change this run's 95 missing
occurrences; fresh compiler and archive evidence must establish any reduction.

The first proposed family is **haptics**, beginning with
`leds-qpnp-vibrator-ldo-tz.ko`. This is a real missing hardware-control endpoint,
with a small pinned source and a target-reference binding, rather than a test
module selected solely to make the count fall.

- Exact public donor: MiCode `Xiaomi_Kernel_OpenSource` commit
  `345999da0be9cd37afdf87b15449d30b585a7091`,
  `drivers/leds/leds-qpnp-vibrator-ldo-tz.c`, 11,614 bytes, SHA-256
  `efe5b9bee02c1fef9dde3f31f8dcc0701aed2494dd1b27d4a30ac16684debbb1`.
- Integration-carried candidate:
  `kernel/sm6225/patches/tapas-extra/leds-qpnp-vibrator-ldo-tz.c`, covered by
  integration commit `1f827a7e2a48521534a1e8eccf115a56d91b0246`, SHA-256
  `9700f69f0b97e243146f7b4004dc8620a4f7d5a88b59f6e98564495860874d12`.
- Exact Kbuild declaration: `patches/tapas-extra/Kbuild` has
  `obj-m += leds-qpnp-vibrator-ldo-tz.o`. Its hard-coded historical host include
  paths are not a reproducible build integration and must be replaced by
  scoped generated build inputs, not copied into the new route.
- Source-compatible match: `qcom,qpnp-vibrator-ldo-tz`; DTBO45 node
  `/fragment@7/__overlay__/vibrator_gpio` has that compatible and local
  `status = "ok"`. DTBO45 SHA-256 is
  `6cb9772ae09463f9e31efbd0613efd910da330de9823c36ef5d6a5fe23649fce`.
- The active implementation parses `vib,en-gpio`, drives that GPIO from
  LED-class brightness operations, and switches it off on suspend. Much of
  the older regmap/overdrive/timer code is disabled or commented out in the
  pinned donor itself; those paths must not be advertised as implemented or
  tested. Port the actual GPIO behavior and preserve its error reporting.

A future authorized implementation batch should register **only this real
haptics module** in the generated overlay, derive dependencies/includes from
the pinned source and current headers, and compile with the same GKI/SoC
configuration. Review the carried GPIO-flags change and the `platform_device`
include / void-remove changes against 6.18; merely having a previous source
copy does not establish a successful compiler result. Keep its failure
visible if a new interface or symbol is unresolved.

Acceptance for that compile batch is a real ELF64 AArch64 module with the
expected compatible, release/vermagic and dependency resolution, a new source
receipt, and an archive-backed final coverage reconciliation. It would close
at most one occurrence (95 to 94), while leaving every other requirement
intact. Compilation alone still cannot certify haptics behavior or a native
HarmonyOS haptics service. No new kernel/driver compilation or phone write
was performed here.

After that bounded route is proven, the 25-output Qualcomm audio core family
is the largest coherent public-source port batch. Its pinned OPlus Kbuilds
already declare all 25 missing names, and the target references corroborate
Bengal audio/WCD937x. Its DSP IPC, SoundWire, codec and amplifier dependencies
must be ported as real code; the three amplifier variants remain separate
source/integration gaps. A passing display/KGSL compile is not evidence that
this audio family was compiled.

## Complete ordered missing-entry ledger

Positions are the zero-based values from the original coverage report, not
line numbers. Both ST NFC occurrences are retained. Every row is absent from
the verified final archive under its normalized exact name. The full machine
ledger adds source declaration paths/lines where established.

| Stock position (zero-based) | Missing entry | Family / classification | Source-backed disposition |
| --- | --- | --- | --- |
| 3 | `phy-qcom-ufs-qmp-v4.ko` | Generic UFS PHY / `legacy_platform_gap` | Pinned MiCode PHY Makefile builds generic v4 and Khaje modules separately; built Khaje is not a proven rename. Port generic source or prove a reviewed functional replacement; retain missing entry. |
| 4 | `phy-xgene.ko` | XGene PHY / `legacy_platform_gap` | No qualifying output or built-in proof. Source/config/applicability not established from retained evidence; do not omit based only on its platform-sounding name. |
| 8 | `clk-rpm.ko` | Legacy RPM clock / `legacy_platform_gap` | Pinned MiCode clock Makefile separately declares clk-rpm and clk-smd-rpm. Built SMD clock is not a filename alias; exact target applicability still needs proof. |
| 38 | `guestvm_loader.ko` | Guest VM loader / `legacy_platform_gap` | No qualifying output or invoked source family. Identify original loader ABI and target requirement; generic Gunyah output is not a proven replacement. |
| 44 | `hung_task_enh.ko` | WALT panic policy / `explicitly_excluded` | vendor-modules.sh filters this registry target because it embeds WALT-private task storage. Do not re-enable or fake the struct merely to compile; requirement remains open pending real policy adaptation. |
| 51 | `frpc-adsprpc.ko` | FastRPC / `carried_source_not_invoked` | Integration patches/adsprpc-515/Kbuild declares exact output and carries source. No current baseline/media build route invokes it; remoteproc module is not a FastRPC replacement. |
| 55 | `qcom_rpm.ko` | Legacy RPM transport / `legacy_platform_gap` | No qualifying output. Final GKI explicitly disables CONFIG_MFD_QCOM_RPM; built rpm-smd/qcom_rpmh names do not prove equivalence. |
| 65 | `qpnp-pdphy.ko` | QPNP PD PHY / `legacy_platform_gap` | No qualifying output or built-in proof. Built RT1711H Type-C stack is not a proven replacement for this distinct stock entry. |
| 73 | `usb_f_diag.ko` | USB diagnostic function / `legacy_platform_gap` | No qualifying output or built-in proof. Other built gadget functions are distinct; locate real diagnostic source/config and native service contract. |
| 82 | `fpc1020_platform_tee.ko` | Fingerprint / `carried_source_not_invoked` | Integration patches/tapas-extra/Kbuild declares exact outputs and carries source, but is never selected. Secure biometric userspace and physical variant are separate unverified work. |
| 83 | `goodix_fp.ko` | Fingerprint / `carried_source_not_invoked` | Integration patches/tapas-extra/Kbuild declares exact outputs and carries source, but is never selected. Secure biometric userspace and physical variant are separate unverified work. |
| 89 | `qpnp-smb5-main.ko` | Legacy PMIC charging / `legacy_platform_gap` | No qualifying outputs. Built nopmi/bq2589x/SC8551/SM5602/qti_battery_charger are different drivers, not automatic aliases. Establish each legacy/variant applicability with source and selected DT. |
| 90 | `qcom-qpnp-qg.ko` | Legacy PMIC charging / `legacy_platform_gap` | No qualifying outputs. Built nopmi/bq2589x/SC8551/SM5602/qti_battery_charger are different drivers, not automatic aliases. Establish each legacy/variant applicability with source and selected DT. |
| 91 | `qcom-smb1398-charger.ko` | Legacy PMIC charging / `legacy_platform_gap` | No qualifying outputs. Built nopmi/bq2589x/SC8551/SM5602/qti_battery_charger are different drivers, not automatic aliases. Establish each legacy/variant applicability with source and selected DT. |
| 92 | `qcom-smb1355-charger.ko` | Legacy PMIC charging / `legacy_platform_gap` | No qualifying outputs. Built nopmi/bq2589x/SC8551/SM5602/qti_battery_charger are different drivers, not automatic aliases. Establish each legacy/variant applicability with source and selected DT. |
| 115 | `msm-tsens-driver.ko` | Legacy TSENS / `legacy_platform_gap` | Pinned MiCode thermal Makefile separately builds THERMAL_TSENS_LEGACY msm-tsens-driver and QCOM_TSENS qcom_tsens. Reference base DTB1 has qcom,tsens24xx; built qcom_tsens is not proof legacy support exists. |
| 121 | `mi_thermal_interface.ko` | Xiaomi thermal policy / `explicitly_excluded` | Daily importer registers exact module and copies source, but vendor-modules.sh explicitly filters it. Exclusion is not coverage or proof no thermal interface is needed; port actual policy/notifier contract. |
| 127 | `leds-aw2016.ko` | AW2016 LEDs / `legacy_platform_gap` | No qualifying output or built-in proof. QTI flash/tri-LED modules are different implementations; locate exact source and DT/variant evidence. |
| 131 | `leds-qpnp-vibrator-ldo-tz.ko` | haptics / `carried_source_not_invoked` | Integration tapas-extra source and exact pinned MiCode source exist; selected reference DTBO45 declares matching compatible/status ok. No current build route invokes it. Recommended first bounded hardware port. |
| 132 | `mi_wmark.ko` | Xiaomi Binder/memory policy / `xiaomi_policy_gap` | No corresponding artifact or active import/build route. CONFIG_ANDROID_BINDER_IPC=y and binder_init do not implement these distinct Xiaomi modules. Establish source and intended policy/ABI, not cosmetic renaming. |
| 133 | `binder_prio.ko` | Xiaomi Binder/memory policy / `xiaomi_policy_gap` | No corresponding artifact or active import/build route. CONFIG_ANDROID_BINDER_IPC=y and binder_init do not implement these distinct Xiaomi modules. Establish source and intended policy/ABI, not cosmetic renaming. |
| 134 | `ipa_fmwk.ko` | IPA/data / `techpack_not_invoked` | IPA family is not selected. No exact ipa_fmwk object declaration found in the fetched OPlus descriptor subset; identify legacy framework owner separately, do not alias to ipam. |
| 143 | `icc-test.ko` | Interconnect test / `legacy_platform_gap` | No qualifying output or builtin proof. icc-debug is a distinct filename and not a reviewed replacement; test/debug classification does not authorize omission. |
| 156 | `coresight-hwevent.ko` | CoreSight hardware events / `legacy_platform_gap` | No qualifying output. Reference base DTB1 declares qcom,coresight-hwevent; other CoreSight components do not implement this missing endpoint. |
| 165 | `stm_nfc_i2c.ko` | NFC / `nfc_source_gap` | TAPAS_OPLUS mode omits NFC rows; bootstrap has no ST/NXP source checkout. Actual Tapas NFC applicability remains unresolved; preserve strict requirement and duplicate stock occurrence. |
| 166 | `q6_notifier_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 167 | `spf_core_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 168 | `audpkt_ion_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 169 | `gpr_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 170 | `audio_pkt_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 171 | `q6_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 172 | `adsp_loader_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 173 | `audio_prm_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 174 | `q6_pdr_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 175 | `pinctrl_lpi_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 176 | `swr_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 177 | `swr_ctrl_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 178 | `snd_event_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 179 | `wcd_core_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 180 | `mbhc_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 181 | `wcd9xxx_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 182 | `stub_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 183 | `machine_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 184 | `bolero_cdc_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 185 | `va_macro_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 186 | `tx_macro_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 187 | `rx_macro_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 188 | `fs1815_dlkm.ko` | Audio amplifiers / `audio_variant_source_gap` | Full pinned OPlus tree has no fs1815-named source path. Establish exact Xiaomi/Foursemi target source and module declaration; absence of that filename is not proof all suitable sources are unavailable. |
| 189 | `aw87xxx_dlkm.ko` | Audio amplifiers / `audio_variant_source_gap` | Pinned OPlus tree has candidate code under vendor/oplus/kernel/audio/codecs/, outside bootstrap vendor/qcom/opensource/audio-kernel sparse scope. Exact Xiaomi variant and _dlkm output integration unverified. |
| 190 | `sipa_dlkm.ko` | Audio amplifiers / `audio_variant_source_gap` | Pinned OPlus tree has candidate code under vendor/oplus/kernel/audio/codecs/, outside bootstrap vendor/qcom/opensource/audio-kernel sparse scope. Exact Xiaomi variant and _dlkm output integration unverified. |
| 191 | `wsa881x_analog_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 192 | `wcd937x_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 193 | `wcd937x_slave_dlkm.ko` | Qualcomm audio core / `techpack_not_invoked` | OPlus audio-kernel Kbuild declares this exact output. TAPAS_OPLUS audio row exists; tapas-media invokes display/graphics only. Build and port actual audio source; stub_dlkm is the named Qualcomm codec source, not permission for a fake stub. |
| 194 | `btpower.ko` | Bluetooth/FM / `techpack_not_invoked` | Pinned OPlus bt-kernel descriptors declare exact objects; bt target is never invoked by this run. |
| 195 | `bt_fm_slim.ko` | Bluetooth/FM / `techpack_not_invoked` | Pinned OPlus bt-kernel descriptors declare exact objects; bt target is never invoked by this run. |
| 196 | `radio-i2c-rtc6226-qca.ko` | Bluetooth/FM / `techpack_not_invoked` | Pinned OPlus bt-kernel descriptors declare exact objects; bt target is never invoked by this run. |
| 197 | `camera.ko` | Camera / `techpack_not_invoked` | Pinned OPlus camera-kernel source and camera target exist; camera is not selected. Exact chipset config, sensors and output contract still require a compile slice. |
| 198 | `gsim.ko` | IPA/data / `techpack_not_invoked` | Pinned OPlus dataipa descriptors declare exact objects. TAPAS_OPLUS REPOS has no ipa row, unlike historical Kalama mode; adding source alone cannot build these. |
| 199 | `ipam.ko` | IPA/data / `techpack_not_invoked` | Pinned OPlus dataipa descriptors declare exact objects. TAPAS_OPLUS REPOS has no ipa row, unlike historical Kalama mode; adding source alone cannot build these. |
| 200 | `ipanetm.ko` | IPA/data / `techpack_not_invoked` | Pinned OPlus dataipa descriptors declare exact objects. TAPAS_OPLUS REPOS has no ipa row, unlike historical Kalama mode; adding source alone cannot build these. |
| 201 | `rndisipam.ko` | IPA/data / `techpack_not_invoked` | Pinned OPlus dataipa descriptors declare exact objects. TAPAS_OPLUS REPOS has no ipa row, unlike historical Kalama mode; adding source alone cannot build these. |
| 202 | `ipa_clientsm.ko` | IPA/data / `techpack_not_invoked` | Pinned OPlus dataipa descriptors declare exact objects. TAPAS_OPLUS REPOS has no ipa row, unlike historical Kalama mode; adding source alone cannot build these. |
| 203 | `rmnet_core.ko` | RMNet / `techpack_not_invoked` | Pinned OPlus datarmnet core/ext-wlan descriptors declare exact objects. Target rows exist but media script never invokes them. |
| 204 | `rmnet_ctl.ko` | RMNet / `techpack_not_invoked` | Pinned OPlus datarmnet core/ext-wlan descriptors declare exact objects. Target rows exist but media script never invokes them. |
| 205 | `rmnet_wlan.ko` | RMNet / `techpack_not_invoked` | Pinned OPlus datarmnet core/ext-wlan descriptors declare exact objects. Target rows exist but media script never invokes them. |
| 207 | `msm-mmrm.ko` | MMRM / `techpack_not_invoked` | Pinned OPlus MMRM driver/test descriptors declare exact objects. mmrm row exists but is not invoked; a test module remains required by current strict list. |
| 208 | `mmrm_test_module.ko` | MMRM / `techpack_not_invoked` | Pinned OPlus MMRM driver/test descriptors declare exact objects. mmrm row exists but is not invoked; a test module remains required by current strict list. |
| 209 | `stm_nfc_i2c.ko` | NFC / `nfc_source_gap` | TAPAS_OPLUS mode omits NFC rows; bootstrap has no ST/NXP source checkout. Actual Tapas NFC applicability remains unresolved; preserve strict requirement and duplicate stock occurrence. |
| 210 | `nxp-nci.ko` | NFC / `nfc_source_gap` | TAPAS_OPLUS mode omits NFC rows; bootstrap has no ST/NXP source checkout. Actual Tapas NFC applicability remains unresolved; preserve strict requirement and duplicate stock occurrence. |
| 211 | `tz_log_dlkm.ko` | SecureMSM/crypto / `techpack_not_invoked` | Pinned OPlus SecureMSM Kbuild declares exact object. securemsm row exists but is not invoked. Genuine implementation and firmware/userspace ABI remain required; no fake-success wrappers. |
| 212 | `qcedev-mod_dlkm.ko` | SecureMSM/crypto / `techpack_not_invoked` | Pinned OPlus SecureMSM Kbuild declares exact object. securemsm row exists but is not invoked. Genuine implementation and firmware/userspace ABI remain required; no fake-success wrappers. |
| 213 | `qcrypto-msm_dlkm.ko` | SecureMSM/crypto / `techpack_not_invoked` | Pinned OPlus SecureMSM Kbuild declares exact object. securemsm row exists but is not invoked. Genuine implementation and firmware/userspace ABI remain required; no fake-success wrappers. |
| 214 | `qce50_dlkm.ko` | SecureMSM/crypto / `techpack_not_invoked` | Pinned OPlus SecureMSM Kbuild declares exact object. securemsm row exists but is not invoked. Genuine implementation and firmware/userspace ABI remain required; no fake-success wrappers. |
| 215 | `hdcp_qseecom_dlkm.ko` | SecureMSM/crypto / `techpack_not_invoked` | Pinned OPlus SecureMSM Kbuild declares exact object. securemsm row exists but is not invoked. Genuine implementation and firmware/userspace ABI remain required; no fake-success wrappers. |
| 216 | `qrng_dlkm.ko` | SecureMSM/crypto / `techpack_not_invoked` | Pinned OPlus SecureMSM Kbuild declares exact object. securemsm row exists but is not invoked. Genuine implementation and firmware/userspace ABI remain required; no fake-success wrappers. |
| 217 | `smcinvoke_dlkm.ko` | SecureMSM/crypto / `techpack_not_invoked` | Pinned OPlus SecureMSM Kbuild declares exact object. securemsm row exists but is not invoked. Genuine implementation and firmware/userspace ABI remain required; no fake-success wrappers. |
| 218 | `qseecom_dlkm.ko` | SecureMSM/crypto / `techpack_not_invoked` | Pinned OPlus SecureMSM Kbuild declares exact object. securemsm row exists but is not invoked. Genuine implementation and firmware/userspace ABI remain required; no fake-success wrappers. |
| 219 | `focaltech_ts_i2c.ko` | Touch / `touch_source_gap` | TAPAS_OPLUS touch row points to touch-drivers, but full pinned OPlus tree has no vendor/qcom/opensource/touch-drivers subtree. Supplemental source refs are pinned in input-sources-sm6225.json but not active bootstrap inputs. Establish exact target source, variant and output declarations. |
| 220 | `lct_tp.ko` | Touch / `touch_source_gap` | TAPAS_OPLUS touch row points to touch-drivers, but full pinned OPlus tree has no vendor/qcom/opensource/touch-drivers subtree. Supplemental source refs are pinned in input-sources-sm6225.json but not active bootstrap inputs. Establish exact target source, variant and output declarations. |
| 221 | `xiaomi_touch_game.ko` | Touch / `touch_source_gap` | TAPAS_OPLUS touch row points to touch-drivers, but full pinned OPlus tree has no vendor/qcom/opensource/touch-drivers subtree. Supplemental source refs are pinned in input-sources-sm6225.json but not active bootstrap inputs. Establish exact target source, variant and output declarations. |
| 222 | `goodix_ts_9896.ko` | Touch / `touch_source_gap` | TAPAS_OPLUS touch row points to touch-drivers, but full pinned OPlus tree has no vendor/qcom/opensource/touch-drivers subtree. Supplemental source refs are pinned in input-sources-sm6225.json but not active bootstrap inputs. Establish exact target source, variant and output declarations. |
| 223 | `msm_video.ko` | Video / `techpack_not_invoked` | Pinned OPlus video-driver source and video row exist; not invoked. Match Khaje firmware packet ABI before any later runtime claim. |
| 224 | `qca_cld3_wlan.ko` | WLAN / `techpack_not_invoked` | Pinned OPlus WLAN/platform source and target rows exist; neither wlan_platform nor wlan is invoked. Some outputs use computed names; exact legacy-name mapping remains open, with no qualifying artifact presently built. |
| 225 | `wlan_firmware_service.ko` | WLAN / `techpack_not_invoked` | Pinned OPlus WLAN/platform source and target rows exist; neither wlan_platform nor wlan is invoked. Some outputs use computed names; exact legacy-name mapping remains open, with no qualifying artifact presently built. |
| 226 | `cnss_nl.ko` | WLAN / `techpack_not_invoked` | Pinned OPlus WLAN/platform source and target rows exist; neither wlan_platform nor wlan is invoked. Some outputs use computed names; exact legacy-name mapping remains open, with no qualifying artifact presently built. |
| 227 | `cnss_prealloc.ko` | WLAN / `techpack_not_invoked` | Pinned OPlus WLAN/platform source and target rows exist; neither wlan_platform nor wlan is invoked. Some outputs use computed names; exact legacy-name mapping remains open, with no qualifying artifact presently built. |
| 228 | `cnss_utils.ko` | WLAN / `techpack_not_invoked` | Pinned OPlus WLAN/platform source and target rows exist; neither wlan_platform nor wlan is invoked. Some outputs use computed names; exact legacy-name mapping remains open, with no qualifying artifact presently built. |
| 229 | `icnss2.ko` | WLAN / `techpack_not_invoked` | Pinned OPlus WLAN/platform source and target rows exist; neither wlan_platform nor wlan is invoked. Some outputs use computed names; exact legacy-name mapping remains open, with no qualifying artifact presently built. |
| 231 | `binder_gki.ko` | Xiaomi Binder/memory policy / `xiaomi_policy_gap` | No corresponding artifact or active import/build route. CONFIG_ANDROID_BINDER_IPC=y and binder_init do not implement these distinct Xiaomi modules. Establish source and intended policy/ABI, not cosmetic renaming. |
| 232 | `millet_binder.ko` | Xiaomi Binder/memory policy / `xiaomi_policy_gap` | No corresponding artifact or active import/build route. CONFIG_ANDROID_BINDER_IPC=y and binder_init do not implement these distinct Xiaomi modules. Establish source and intended policy/ABI, not cosmetic renaming. |
| 233 | `millet_core.ko` | Xiaomi Binder/memory policy / `xiaomi_policy_gap` | No corresponding artifact or active import/build route. CONFIG_ANDROID_BINDER_IPC=y and binder_init do not implement these distinct Xiaomi modules. Establish source and intended policy/ABI, not cosmetic renaming. |
| 234 | `millet_hs.ko` | Xiaomi Binder/memory policy / `xiaomi_policy_gap` | No corresponding artifact or active import/build route. CONFIG_ANDROID_BINDER_IPC=y and binder_init do not implement these distinct Xiaomi modules. Establish source and intended policy/ABI, not cosmetic renaming. |
| 235 | `millet_oem_cgroup.ko` | Xiaomi Binder/memory policy / `xiaomi_policy_gap` | No corresponding artifact or active import/build route. CONFIG_ANDROID_BINDER_IPC=y and binder_init do not implement these distinct Xiaomi modules. Establish source and intended policy/ABI, not cosmetic renaming. |
| 236 | `millet_pkg.ko` | Xiaomi Binder/memory policy / `xiaomi_policy_gap` | No corresponding artifact or active import/build route. CONFIG_ANDROID_BINDER_IPC=y and binder_init do not implement these distinct Xiaomi modules. Establish source and intended policy/ABI, not cosmetic renaming. |
| 237 | `millet_sig.ko` | Xiaomi Binder/memory policy / `xiaomi_policy_gap` | No corresponding artifact or active import/build route. CONFIG_ANDROID_BINDER_IPC=y and binder_init do not implement these distinct Xiaomi modules. Establish source and intended policy/ABI, not cosmetic renaming. |

## Verification and limits

The local reconciliation asserts archive-path equality, 95 ordered missing
occurrences, 94 distinct missing names, an exact one-to-one classification of
every occurrence, 46 inspected exact OPlus output declarations, and a category
sum of 95. It does not modify or rerun the strict project coverage gate.

`python3 -B tools/hmos.py check` passed (`workspace-consistency-only`).
`python3 -B -m unittest discover -s tests -v` passed all **90 tests**. Logs are
`work/vendor-coverage-gaps/workspace-check.log` and `tool-tests.log`. These
checks do not turn the existing final baseline coverage failure into a pass.

Only this new document and `work/vendor-coverage-gaps/` were authored for this
investigation. The existing driver profile, pinned integration, lock files,
coverage map and build scripts remain authoritative. The separate native
HDF/IPC candidate needs its own compiler and final-audit evidence. No commit,
push, workflow dispatch, phone write, firmware execution or runtime claim is
part of this record.
