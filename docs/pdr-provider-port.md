# PDR provider source preparation and build admission

The actual Qualcomm audio ADSP client calls `pdr_add_service_lookup()`, while its
MODEM_ROOT path uses ordinary `pdr_add_lookup()`. These operations have different
semantics. A named-service subscription locates a relative protection domain and
then subscribes to its absolute `domain/service` notifier path. Renaming the
call to ordinary lookup would silently monitor a different object.

`patches/pdr/manifest.json` selects separate corrected patches for ACK
`ff4a6c3bb0f471a9dd186293a47b62c83829b97d` and reconstructed SoC tree
`3ddaf72a978d520b5ce6aa5e25d5a21d13f9787f` from upstream
`fc30e54174d254ff7f33622a9278e4435f6718d2`. Each changes only
`drivers/soc/qcom/pdr_interface.c` and `include/linux/soc/qcom/pdr.h`.
The implementation/export module is `pdr_interface.ko`; `qcom_pdr_msg.ko`
separately supplies QMI descriptors.

The corrected source initializes lookup kind before publishing, retains a
separate immutable relative domain for discovery/duplicates, bounds joined
paths to the actual protocol field, and rejects service restart only after
locked membership validation. The disabled SoC declaration returns
`ERR_PTR(-EOPNOTSUPP)`. Thirteen bounded host source-contract checks are recorded
as a preparation snapshot. They compile eight actual functions per provider
under explicitly limited fixtures; this is not real kernel, QMI or DSP runtime.

## Complete source checks and repeatability

The helper has two explicit actions:

```sh
python3 tools/pdr_build.py prepare --provider ack --source-root "$BUILD_ROOT/k618/ws/common"
python3 tools/pdr_build.py prepare --provider soc --source-root "$BUILD_ROOT/k618/soc"
python3 tools/pdr_build.py verify-source --provider ack --source-root "$BUILD_ROOT/k618/ws/common"
python3 tools/pdr_build.py verify-source --provider soc --source-root "$BUILD_ROOT/k618/soc"
```

`--receipt` defaults to `.hmos-pdr-source.json` under that source root.
`--manifest-root` permits the copied overlay manifest directory. No Git HEAD is
required or inferred: the helper checks the complete exact before/after C and
header bytes, the variant's declared source identity and the selected patch.
Both allowed paths must be present; omission cannot count as verification.

Application uses separate temporary Git metadata with an explicit worktree,
clears inherited Git environment overrides, checks the actual text patch
strictly, applies it, then rereads both full files before publishing a receipt.
An ignored parent repository cannot silently skip the patch and return success.
The helper rejects path creation/removal/renaming, binary patches, extra files,
unknown/mixed data, symlinks, nonregular files and unsupported receipts.

A second prepare verifies an existing complete matching receipt and exact
postimages without writing or applying again. Known preimages restored by a
build reset require real application again, even if a recognized receipt
remains. Already-patched files without the current matching receipt are not
adopted. Receipts must have the exact complete source-scoped record, including
all false proof flags; missing fields or a promoted compile/runtime claim fail.
This is integrity/consistency checking, not a cryptographic authorship signature.

## Both build modes and reset boundaries

Provider hooks run in both Android baseline and native-interface modes. They
are generated into the copied integration overlay; the pinned submodule stays
pristine. The common ACK hook runs before GKI defconfig/build. The SoC hook runs
after `k618_soc_kbuild.py copies` and before config/Kbuild/compilation, so it
survives Gate4's resets and `tapas_base`'s later destructive SoC checkout.
Every repeated SoC build rechecks the same source contract.

Overlay identity/reuse checks include the helper, manifest, both patch bytes
and generated GKI/SoC scripts. Audio prioritizes the SoC header tree and uses
its actual `Module.symvers`; both provider implementations and their consumers
must rebuild before any new export/CRC closure can be asserted. Source-only
receipts are not a replacement for that compile/link evidence.

The baseline workflow retains both receipts and all four full postimage source
snapshots under `build/k618/ws/common/` and `build/k618/soc/`. It retains the
selected manifest/two patches under `common-provider/`; every retained file is
included in the artifact checksum index. Run metadata records the same required
common-provider identity in baseline and native modes, including failed attempts.

## Native identity and VM admission

Native series metadata now declares the selected common-provider manifest.
This changes the series digest while preserving the eight native patch bodies
and the sparse HDF application contract. Sparse native apply records only this
requirement and explicitly does not claim either PDR provider was verified.

Actual candidate verification, direct VM preparation and bundle verification
require matching current captured manifest/patches, both complete provider
source receipts and all source snapshots. The host bundle contains nineteen
checked files: its prior ten plus nine provider evidence members. These host
source inputs are not added to the guest initramfs, whose executable/device
composition and basic test behavior remain unchanged.

The PM route independently revalidates the actual basic bundle/result/console
and carries its verified provider source evidence before using identical
Image/config/stack bytes. A metadata declaration or historical basic PASS
cannot skip these current evidence checks.

Historical native eight-patch build `47799487292` and basic/PM VM `47804503664`
remain valid for their recorded no-PDR source identity and harness. The current
PDR-selected admission correctly refuses those older artifacts. Reproduce them
with their recorded harness; do not rewrite their provenance or weaken current
admission. A fresh build/runtime cycle is required for the new common port.

## Remaining limitations

Neither source preparation nor a core-interface QEMU pass establishes new
PDR export CRCs or loaded-provider behavior. Read fresh real `Module.symvers`,
check actual ELF exports/importer versions in one selected provider set, and
reject duplicate `pdr_interface` identities/exports. No simultaneous loading of
both alternative providers is implied.

Inherited lifetime/transport issues remain: service release before indack work
is drained, callback producers that can enqueue during teardown, nonprogressing
locator pages and stale optional fields, duplicated notifier lookups, source
endpoint/connectivity and queued-ACK races, opaque-pointer ABA, and audio client
registration/error handling. The host release test is quiescent only. These
patches do not claim concurrent teardown, firmware/QMI transport, remote DSP,
Tapas audio hardware, complete drivers or commercial HarmonyOS 7 compatibility.
