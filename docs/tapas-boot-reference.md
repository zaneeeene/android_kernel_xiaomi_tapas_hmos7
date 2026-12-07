# Tapas public OTA boot reference

The port now has a byte-verified **public OTA reference** for boot-image layout
and Android first-stage inputs. This is source material for the HarmonyOS 7
bring-up; it is not a working port, an image recipe, a physical-device partition
dump or proof that a bootloader will accept a constructed image. No firmware
was executed, mounted or written to a phone.

## Exact selected input

The public Xiaomi package is
`tapas_global-ota_full-OS2.0.209.0.VMTMIXM-user-15.0-e4778deae7.zip`.
Its `pre-device` is exactly `tapas`; the post-build fingerprint declares Android
15 / SDK 35 and `OS2.0.209.0.VMTMIXM`. The initial `bigota.d.miui.com`
endpoint returned 403; acquisition resolved to Xiaomi's `cdnorg.d.miui.com`
endpoint. Both exact URLs and selected byte identities are recorded in
`provenance/tapas-boot-reference.json`.

The payload metadata's actual SHA-256 is
`3ce939b2915014e65f3fa9e66be6e26e8ac1342ac0bca0c446db19b7acc98859`.
Each of the eight selected partition images was reconstructed with operation
and manifest digest checks, then independently SHA-256 hashed. The full OTA ZIP
was not retained or fully hashed; an OEM signature was not authenticated. The
recorded complete-image digests identify the selected reference bytes, without
claiming those other checks.

Six images differ from the upstream integration's stored stock pins even
though the firmware label is the same. `system_dlkm` and `vendor_dlkm` match
exactly. The upstream pins remain intact; a matching label cannot substitute
for exact bytes. The upstream stock profile also records SDK 33, whereas this
OTA's metadata declares SDK 35. Do not conflate these two observations.

## Observed v4 layout

`tools/boot_layout.py IMAGE` reads the reviewed Android v4 boot and vendor-boot
headers, validates component/table bounds and reports offsets and digests. It
does not extract files, rebuild images, change headers or invoke a bootloader.
The format authority is the checksum-pinned AOSP `bootimg.h` reference recorded
in its output and the provenance receipt. Unsupported versions, malformed
sizes, overlapping fragments and unterminated strings fail inspection.

| Reference image | File bytes | Header / page | Actual payload |
| --- | ---: | --- | --- |
| `boot.img` | 100,663,296 | v4 / 4,096 | 47,577,600-byte kernel; no generic ramdisk |
| `init_boot.img` | 8,388,608 | v4 / 4,096 | No kernel; 2,233,951-byte generic ramdisk |
| `vendor_boot.img` | 100,663,296 | v4 / 4,096 | 15,021,224-byte vendor ramdisk; 1,305,231-byte concatenated DTBs |

These are **file lengths**, not independently verified physical GPT sizes.
Trailing bytes are reported without interpreting them as free space or usable
image capacity. The v4 boot-signature-size fields are zero; this does not prove
that the images are unsigned or that AVB is disabled.

The vendor image declares one type-1 platform ramdisk fragment, an empty name
and sixteen zero board-ID words. Its table is 108 bytes; all vendor-ramdisk
bytes belong to that fragment. Its 125-byte bootconfig declares Qualcomm
hardware, memory cgroups, sequential module loading and USB controller
`4e00000.dwc3`. The kernel address, ramdisk address and DTB address fields are
`0x8000`, `0x1000000` and `0x1f00000`; they are observed header values, not
tested load addresses for the new kernel.

## Device-tree and ramdisk observations

The vendor DTB payload contains **six** complete concatenated trees. Index 1
declares `qcom,khaje` with MSM cells `[0x24a, 0x10000]` and zero board cells.
The reference DTBO image contains **49** entries. Index 45 declares the model
`Qualcomm Technologies, Inc. KHAJE IDP nopmi tapas`, board cells `[0x20022, 0]`
and PMIC cells `[0x2d, 0, 0, 0]`. Its MSM cells are `[0x206, 0x10000]`.

Those index locations and several IDs corroborate the existing reference
profile, but the base and overlay MSM values differ. This static inspection
does not establish bootloader selection rules, successful overlay application
or which pair the user's unit actually selects. Neither the profile nor the
upstream DTB hashes were overwritten. Per-tree identities are in the receipt.

Bounded host LZ4 decompression and a read-only `newc` walk found:

- The generic ramdisk expands to 4,165,632 bytes and 16 entries. It has a real
  2,849,144-byte Android `init` executable and `snapuserd` service configuration.
- The vendor ramdisk expands to 41,210,880 bytes and 269 entries. It contains
  `first_stage_ramdisk/fstab.default` and `fstab.emmc`, with the stock kernel
  modules and first-stage metadata. It does not supply an `init` entry.
- The default fstab includes logical, slot-selected Android system/vendor and
  dlkm mounts, with ext4/EROFS alternatives and AVB flags. The eMMC fstab uses
  ext4 alternatives. Both declare F2FS metadata and userdata, with Android
  encryption/key-directory settings, plus modem, DSP and Bluetooth firmware
  mounts. These are declarations; no filesystem or decryption was attempted.

Only header/DT/entry metadata, hashes and this summary are committed. Image
bytes, extracted trees, executables, ramdisk text and acquisition logs remain
under ignored `local/` and `work/tapas-stock/` directories.

## Consequences for the port

The HarmonyOS early-init integration must account for the generic ramdisk,
vendor ramdisk, DTBs and bootconfig independently. Replacing a kernel Image
alone leaves the Android `init` and Android mount graph in control. Conversely,
copying the Kirin donor ramdisk does not establish Qualcomm storage discovery,
logical partition mapping, firmware mounts or the user's encrypted data layout.
The commercial donor's `/log`, `/misc` and HMFS userdata declarations also need
explicit adaptation; there is no validated merged mount plan yet.

The upstream experimental Android boot constructor remains pinned to its own
different stock inputs and must not be bypassed by relabeling these images.
No HarmonyOS boot image was assembled from this audit. Candidate assembly
requires the rebuilt kernel/modules, reviewed device-tree changes, an actual
Qualcomm early-init and mount plan, and a separately authorized device test.
