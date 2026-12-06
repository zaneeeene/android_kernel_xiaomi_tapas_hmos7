# Observed HarmonyOS 7 donor contracts

## Identity and analysis boundary

This records observations from the Mate 60 `BRA-AL00` full base package
`BRA-LGRP1-CHN 207.0.0.111(SP10)`, acquired on 2026-12-06. The complete
6,951,202,460-byte ZIP SHA-256 was computed and matches Huawei's advertised
`cc9602470e03cfae71302ff2c785c62fa63a0cc6e69ab5d323003f85288bfc69`.
The extraction report also verifies update.bin CRC32/size and all seven selected
image SHA-256 values against their component table. This establishes byte
identity to the advertised package, not OEM signature trust or Tapas support.

No donor binary was executed, no image was mounted, and no phone was modified.
These are static filesystem/configuration observations. They neither verify
runtime Binder semantics nor demonstrate that a proposed kernel patch satisfies
the commercial donor's ABI. Exact ioctl behavior still needs separate analysis
and target runtime tests.

The ignored local evidence is retained under:

- `local/donor-mate60-hmos7/extraction-report.json`: package and image integrity.
- `work/donor-analysis/text-inventory.json`: 672 selectively extracted files,
  2,481,707 bytes total, each with source image/path, byte count and SHA-256.
- `work/donor-analysis/observed-contracts.json`: account/device/mount expectations.
- `work/donor-analysis/kernel-contract-text-matches.json`: 86 matching lines
  with source-relative paths and line numbers.
- `work/donor-analysis/ramdisk-inventory.json`: 253 ramdisk entries, including
  18 regular files. Symlink targets are recorded without creating links.

Only summaries and provenance are tracked; extracted firmware remains ignored.

## Native read-only filesystem tools

Official `erofs-utils` v1.9.4 was built natively for the ARM Termux host from
`https://kernel.googlesource.com/pub/scm/linux/kernel/git/xiang/erofs-utils`,
commit `f36cadb5c563995ab3aa8572a60ed6b721b9557d`. Source and output live in
`local/host-tools/erofs-utils`; provenance is in
`work/donor-analysis/host-tools.json`.

Build dependencies added with `apt-get install --no-upgrade`: autoconf,
automake, libtool and their m4/perl/libandroid-utimes dependencies. No installed
packages were upgraded or removed. Configure ran under Bash with
`ac_cv_func_copy_file_range=no` because the host's linker check finds that
symbol while the Android API headers hide its declaration. The normal fallback
copy implementation remains enabled. `CFLAGS=-O2 -std=gnu11 -D_GNU_SOURCE`.
Only the library, dump and fsck directories were built; mounting is unnecessary.

```sh
local/host-tools/erofs-utils/dump/dump.erofs --ls --path=/ local/donor-mate60-hmos7/system.img
local/host-tools/erofs-utils/dump/dump.erofs --cat --path=/system/etc/passwd local/donor-mate60-hmos7/system.img
```

Both system and vendor use readable standard EROFS images. Host tools support
LZ4/LZ4HC, MicroLZMA, DEFLATE and Zstandard. The image files are only opened for
reading. Running a source-built filesystem utility is separate from executing
the proprietary programs contained in the image.

## Boot and rootfs layout

The 4 MiB ramdisk image starts with `HARMONY!` and a 2,048-byte-page boot header.
Its gzip payload starts at offset 2,048, has 3,444,369 compressed bytes, and
expands to an 8,179,200-byte newc archive. `/init` is a symlink to
`bin/init_early`; that ELF is 493,376 bytes with SHA-256
`6f2033c9ac290dfb0171ad88e93bb76439b4ff619f003c7af927cb8290fbda95`.
The ramdisk contains musl namespace configuration and supporting libraries.

The system EROFS is a rootfs containing `/system`, with symlinks for `/bin`,
`/etc`, `/init`, `/lib` and `/usr`. Its actual system init and HDF manager were
extracted read-only for static ABI inspection:

- `work/donor-analysis/files/system/system/bin/init`
- `work/donor-analysis/files/system/system/bin/hdf_devmgr`
- `work/donor-analysis/ramdisk-root/bin/init_early`

Stock vendor fstab mounts the system root at `/usr` and uses hardcoded Kirin
`/dev/block/platform/fa500000.ufs/by-name/...` paths. It declares required
system/vendor/sys_prod/chip_prod/cust/version/preload/patch mounts, with `hvb`
verification flags. Userdata is `hmfs`, including fscrypt, compression,
deduplication and case-folding expectations. This fstab cannot be reused as a
Tapas partition recipe or treated as evidence of support in ordinary F2FS.

`/system/etc/init.cfg` imports a vendor configuration selected by
`ohos.boot.hardware`. The observed vendor supplies `init.kirin9000s.cfg`.
Tapas needs an explicit hardware/partition/boot adaptation; retaining Kirin
initialization merely because it appears in the donor is not an implementation.

Both rootfs and ramdisk contain an `anco_hmos` directory. The inspected BASE,
CUST and PRELOAD package tables have no `anco_hmos` image component. Directory
presence alone does not establish a missing mandatory partition. Conversely,
stock fstab's required `version` and `preload` mounts must be resolved before
an image assembly can be described as bootable. Matching auxiliary packages
are documented in `donor-research-2026-12-06.md`.

## Identity and device-node expectations

Observed account IDs from `/system/etc/passwd` and `/system/etc/group`:

| Account/group | UID | GID |
|---|---:|---:|
| `root` | 0 | 0 |
| `system` | 1000 | 1000 |
| `shell` | 2000 | 2000 |
| `access_token` | 3020 | 3020 |
| `input_user_host` | 3029 | 3029 |
| `sensor_host` | 3033 | 3033 |
| `hdf_devmgr` | 3044 | 3044 |
| `code_sign` | 3074 | 3074 |
| `hdf_ext_devmgr` | 3085 | 3085 |
| `audio_host` | 3127 | 3127 |
| `foundation` | 5523 | 5523 |

`uhdf_driver` is group 3066. Its presence is a group identity observation,
not an additional daemon UID.

The donor's uevent rules explicitly name `/dev/binder`, `/dev/hwbinder`,
`/dev/vndbinder`, `/dev/ashmem`, `/dev/access_token_id`, `/dev/HDF*` and HDF
input/event nodes. The access-token node is assigned UID/GID 3020, mode 0666.
Kernel-side authorization and SELinux remain separate controls; node mode
alone is not a sufficient security implementation.

Both main init and `access_token.cfg` invoke `load_access_token_id`. The
access-token service runs under the `access_token` account through `sa_main`.
This independently confirms the donor's account identity expectation. It does
not validate every ioctl number, data structure or permission-cache operation
in an OpenHarmony-derived kernel implementation.

## Statically corroborated token wire values

A bounded follow-up inspected the actual system init ELF, SHA-256
`eea5f5c9a0f5a4883fe8ada8b387563c6c5d2cef1d4cdc2984af8bcba2460ae3`
(825,096 bytes, AArch64 little-endian, interpreter
`/lib/ld-musl-aarch64.so.1`). Function identities were recovered from embedded
`.gnu_debugdata`; the observations below come from LLVM disassembly, not donor
execution or an assumed match to a reference source tree.

| Function / instruction VA | Observed ioctl | Bounded interpretation |
|---|---|---|
| `SetSelfTokenID.cfi`, call `0x40a30` | `0x40084102` | Token-family command 2 with an 8-byte token pointer; matches the candidate legacy setter's wire value. |
| `AddPermissionToKernel`, call `0x49c8c` | `0x41044105` | Token-family command 5, 260-byte argument; matches the candidate legacy permission-bitmap wire value. |
| `GetAccessTokenId.cfi`, call `0x3df00` | `0x80044119` | Command 25, 4-byte query; additional feature negotiation absent from the legacy candidate. |
| `SpmAddEntries`, call `0x40910` | `0xc0084110` | Command 16, 8-byte encoded ioctl size. The function allocates a 216-byte request with pointers; the full semantics remain unresolved. |

The new query/SPM path is **not an established boot blocker**. The query's
`EOPNOTSUPP` (95) branch at `0x3e074`–`0x3e090` falls back to real legacy
permission installation at `0x3dea4`. The SPM caller accepts return values
0/95 at `0x3df40`–`0x3df60`; other SPM errors log and also reach the legacy
path at `0x3df88`–`0x3df8c`. An unsupported-command `ENOTTY` response differs
from intended feature negotiation, but the observation does not justify a
fake successful SPM implementation or guessed pointer layout.

The three inspected init/HDF binaries alone do not corroborate Binder-family
commands 30/31/32. Legacy token setter/bitmap wire agreement is useful concrete
evidence, while complete token, Binder, HDF and security behavior remains
unvalidated. This is not a substitute for a kernel compile or runtime tests.

## HDF and subsystem services

`hdf_devmgr.cfg` starts `/system/bin/hdf_devmgr` with UID 3044 and groups
including `uhdf_driver`. It places the process in a legacy memcg and declares
the HDF readiness boot event. `hdf_peripheral.cfg` assigns ownership to
`/dev/hdf_kevent`, input host/events, audio capture/render/control, sensor,
vibrator, light, Wi-Fi and display-related HDF nodes.

These are donor service/device expectations. Whether a particular path is
mandatory, optional or replaced by a userspace VDI requires version-matched
HDF/HDI implementation and runtime evidence. An Android kernel driver or a
device file with the right name does not provide the corresponding service.

The actual `hdf_devmgr` ELF, SHA-256
`0c7f2670b1789bb9041ad9980fadff2df29b9208ea28e58c70750717a42fa8bc`,
imports HDF calling-identity helpers through `libhdf_ipc_adapter` and includes
system/vendor/chip_prod HDF configuration search roots. Config also references
`/dev/dev_mgr`. These narrow static observations do not establish driver
availability, successful service registration or working hardware.

## Storage, memory and code integrity gaps

`storage_daemon.cfg` mounts configfs and references `/config/hmdfs` and
`/config/sharefs`. Its storage service is security-sensitive and depends on
the donor's user/data/encryption behavior. Fake successful filesystem mounts
would not establish these semantics.

`memmgrservice.cfg` configures legacy `/dev/memcg` groups and writes
`memory.app_score` and `memory.zswapd_single_memcg_param`. Kirin init also writes
Huawei hyperhold controls. Mainline/ACK 6.18 does not satisfy these donor
contracts simply by exposing store-only files. Real behavior or an explicitly
reviewed userspace configuration adaptation remains required.

The donor contains a `local_code_sign` service under UID/GID 3074 with
attestation-related permissions. This text establishes that the service exists;
it does not establish exact fs-verity, XPM or code-sign ioctl contracts. Do not
enable Sweet's fake-success integrity patches on the strength of this finding.

## Reproducible local source anchors

| Source image/path | SHA-256 |
|---|---|
| system `/system/etc/passwd` | `4e70786ac3c6ace840da60e0608ef4424c9963298241c827a425c69705abc9b9` |
| system `/system/etc/init.cfg` | `8689c1b1aa4d7d90f262d3ed2920f2943c2332a39b6087665833def217898cf5` |
| system `/system/etc/ueventd.config` | `bb513adfb0ad9ca26546a8aeeaa4673a969378a57b078fdf0d8a39ef741f1212` |
| system `/system/etc/init/access_token.cfg` | `68835b10ea99a3fd1fc0af127d07544c12bd3bdb04ae57361f91bc01f7e1c8f6` |
| system `/system/etc/init/hdf_devmgr.cfg` | `ad8ab3474a1a385b44eb08a7afdbdb23965b4b6ee820542e5684fc7f95f68e8e` |
| system `/system/etc/init/storage_daemon.cfg` | `d66f1c7ee21bc40b8009c904d40059ef26ad46e48e07ba2ab1acf32ca45843bd` |
| system `/system/etc/init/memmgrservice.cfg` | `37513ae9c0a32fa1c83ed4924331b82b9923645823749744a8d216c4a90f441e` |
| vendor `/etc/fstab.kirin9000s` | `fa0a706345f5fa19b1d8ae94fe1a75daa9dceb979f59ee85123d2b781c93743b` |

Each anchor is tied to the verified package and its separately verified image
through the ignored inventories. These observations narrow the port's real
remaining work; they do not promote any hardware row to working.
