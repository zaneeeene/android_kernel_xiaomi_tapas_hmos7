# Verified donor auxiliary images and storage inputs

The researched Mate 60 CUST and PRELOAD R5 packages were acquired on
2026-12-06. Both complete ZIP streams match their advertised SHA-256, and the
selected `version` and `preload` images match their package component hashes.
The local images were hashed again after publication. The public receipt is
[`provenance/hmos7-donor-auxiliary.json`](../provenance/hmos7-donor-auxiliary.json).
Firmware, extracted configuration and full local reports remain ignored.

This resolves acquisition of the two missing read-only mount inputs named in
the donor fstab. It does not establish OEM signature trust, an OEM update-service
pairing, Tapas partition geometry, a bootable image assembly or runtime support.
No donor program was executed, no filesystem image was mounted and no phone
action was performed.

## Acquisition and integrity

| Package | Complete ZIP bytes | Computed SHA-256, matches advertised |
|---|---:|---|
| CUST | 11,174 | `d335f7c74608249e686133ec9f73f6e64394f1006457fa846e7041a1af46e7c9` |
| PRELOAD R5 | 589,503,731 | `8a3f371f4339979d2d2311cd438761bb95a47b941c9ebce652a95f620d0532c8` |

| Selected component | Image bytes | Offset in uncompressed `update.bin` | Verified SHA-256 |
|---|---:|---:|---|
| CUST `version` | 32,768 | 3,011 | `f1db3c1b0f87bd2a3ad54114c4a437d888d4e368a894fc1472484b9cc6aebc75` |
| PRELOAD `preload` | 645,558,272 | 3,013 | `0cafac11929876c450bfebc65aaa1726dfae8d6e442cc5ae807d5b29cd3c38bb` |

Both packages also passed `update.bin` CRC32 and uncompressed-size checks. The
streaming extractor retained only selected image intervals; it did not retain
either complete ZIP or complete `update.bin`. Both selected images have EROFS
superblock magic and were read with the source-built native `dump.erofs`
v1.9.4 described in [the donor ABI notes](donor-abi.md).

The exact public CDN URLs, ETags, component extents and extraction-report hashes
are in the receipt. Local evidence is at:

- `local/donor-mate60-hmos7-cust/extraction-report.json`
- `local/donor-mate60-hmos7-cust/version.img`
- `local/donor-mate60-hmos7-preload-r5/extraction-report.json`
- `local/donor-mate60-hmos7-preload-r5/preload.img`
- `work/donor-auxiliary/inspection.json`
- `work/donor-auxiliary/zip-metadata/`, `files/` and `listings/`

## Actual metadata alignment

The package metadata was read from the selected URLs with the same ETags as
the completed extractions. Each selected ZIP member passed its directory CRC32
and size. `package_info`, `board_list` and auxiliary PTABLE member hashes also
match the corresponding `update.bin` component digests. `VERSION.mbn` and
`update.tag` have ZIP CRC32 and ETag consistency; they are not separate
signature-authenticated statements.

| Metadata | BASE | CUST | PRELOAD R5 |
|---|---|---|---|
| `deviceModel` | `BRA-AL00` | `BRA-AL00` | `BRA-AL00` |
| `packageType` | `BASE` | `CUSTOM` | `PRELOAD` |
| `versionCode` | `20700111` | `20700111` | `20700999` |
| `VERSION.mbn` | `BRA-LGRP1-CHN 207.0.0.111(SP10)` | `BRA-AL00-CUST 207.0.0.111(C00)` | `BRA-AL00-PRELOAD 207.0.0.3(C00R5)` |
| Auxiliary region / CUST code | Not present in these BASE fields | `all/cn` / `C00` | `all/cn` / `C00` |
| `PKG_DATA_TYPE` | `FULL` | `FULL` | `FULL` |

CUST agrees with BASE's model and version code. Its image
`/etc/param/meta.para` identifies marketed CUST version `7.0.0.111(C00)` and
internal version `207.0.0.111(C00)`. It also identifies version component
`Version-BRA-AL00-000001 207.0.0(0058)`.

PRELOAD is independently versioned. Its image `/etc/param/meta.para` explicitly
identifies marketed `7.0.0.3(C00R5)` and internal `207.0.0.3(C00R5)`. The
acquired data therefore corroborates the same model, auxiliary region and
HarmonyOS 7 family, while preserving PRELOAD's different version code. No
captured OEM service response proves that BASE `.111(SP10)` specifically pairs
with this PRELOAD release, and their runtime compatibility has not been tested.
The generic packaging `board_list` is not a Tapas hardware description.

## Selected filesystem configuration

Read-only inspection recorded 25 directory listings and 16 small configuration
files, 8,046 bytes total. The selected scope is the complete `version` root
and PRELOAD `/etc` plus `/BRA-AL00`, for configuration suffixes and files at
most 256 KiB. PRELOAD `/app` was not traversed, and symlinks were not created.
This is a configuration inventory, not a full PRELOAD application/ABI audit.

The version filesystem contains `common_cust/all/cn` and
`special_cust/BRA-AL00/all/cn`. Its parent-CUST configuration references
`/cust/hw/cn`, so the acquired `version` image complements the BASE `cust`
image; it does not replace it. PRELOAD has `/BRA-AL00/all/cn` application
installation/uninstallation lists, launcher configuration and parameter
defaults. Its ordinary `/etc/component_version.txt` contains only the generic
`preload_package` marker; the exact PRELOAD identity comes from `meta.para` and
package metadata.

| Source image / path | SHA-256 |
|---|---|
| version `/etc/param/meta.para` | `6dd0ae03563839fc395e59f322fd848b1a792d54052662d36467a381987e63b5` |
| version `/etc/component_version.txt` | `63f83b4b07048995b888a9f2c0f6307ea8315b214e634ee965c108032d4e5b34` |
| version `/common_cust/all/cn/etc/cust/parent_cust.cfg` | `942eac623f430eedfb58e88b1f87e0174c82246cde6fe3306c2dcd2f6b3154ce` |
| preload `/etc/param/meta.para` | `0dd12b051fd5dc04fa39a29985129aafc20e51e316b9dc9fe6917b194e462c0a` |
| preload `/etc/component_version.txt` | `8cc137eb069cabd3c0380f512d378592a6b1ce400313d11394cd0795d0a08a9d` |

All selected file hashes are retained in the public receipt and tied to the
separately verified source images.

## Tapas fstab adaptation inputs

The actual vendor `/etc/fstab.kirin9000s`, SHA-256
`fa0a706345f5fa19b1d8ae94fe1a75daa9dceb979f59ee85123d2b781c93743b`,
uses `/dev/block/platform/fa500000.ufs/by-name/` paths and declares these
read-only product mounts. The eight filesystem images are now local:

| Donor component | Donor mountpoint | Acquired image bytes |
|---|---|---:|
| system | `/usr` | 4,135,227,392 |
| vendor | `/vendor` | 892,604,416 |
| sys_prod | `/sys_prod` | 2,038,673,408 |
| chip_prod | `/chip_prod` | 714,874,880 |
| cust | `/cust` | 6,361,088 |
| version | `/version` | 32,768 |
| preload | `/preload` | 645,558,272 |
| patch | `/patch_hw` | 28,672 |
| **Image-byte total** | | **8,433,360,896** |

The image-byte total is not a proposed Tapas partition budget. Auxiliary
PTABLE metadata advertises donor allocation values of `version=79691776` and
`preload=1048576000`; neither is measured Tapas geometry. Filesystem image
size, allocated partition size and complete assembly overhead are distinct.

Acquiring these eight inputs does not satisfy every donor fstab row. Additional
obligations include required `/log` and `/misc`, HMFS userdata with encryption,
compression, deduplication and casefold options, and required/nofail
`/vendor/modem/modem_vendor` and `/vendor/modem/modem_driver` mounts. BASE has
`modem_vendor` and `modem_driver` components, but these Kirin components were
not selected or acquired. Their existence does not supply a Qualcomm radio
adaptation. The fstab's paired EROFS/ext4 rows are filesystem alternatives,
not a reason to create duplicate partitions.

The current Tapas profile explicitly leaves partition geometry and boot-header
version null. The baseline repository records a reference header-v4 Android
experiment and extracts stock `fstab.qcom` in its assembly script, but the
actual stock fstab and matching stock images are not available in the selected
local inputs. That reference experiment is not evidence about the user's unit.
No final fstab, partition map or image assembler was generated from these gaps.

Before an actual Tapas storage adaptation can be reviewed, retain:

1. Matching stock `boot`, `init_boot`, `vendor_boot`, DTB/DTBO, bootconfig and
   first-stage fstab with source hashes and exact firmware/variant identity.
2. Read-only evidence of actual by-name targets, block sizes, slot policy and
   dynamic-partition/super metadata. A symlink listing alone does not establish
   partition capacities or available logical-partition extents.
3. An explicit choice of early-init/rootfs handoff and source/mount mapping for
   each required donor mount, including the `/usr` system-root convention.
4. A reviewed storage/encryption implementation and trust/verification design.
   Retaining `hvb` text is not proof of verification; deleting it or substituting
   F2FS for HMFS without semantic work is not a completed adaptation.
5. A measured fit calculation and recovery plan before separately authorized
   device boot or write testing. This work authorizes neither a phone write nor
   a partition resize.

These are concrete remaining inputs and design decisions. No unknown size,
slot, block path or boot-header value has been filled with a donor constant.
