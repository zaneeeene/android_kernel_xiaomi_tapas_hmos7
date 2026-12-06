# HarmonyOS 7 donor research — 2026-12-06

## Result and evidence boundary

A concrete public Huawei HTTPS CDN **HarmonyOS 7 phone donor route exists**.
The selected research candidate is Mate 60, `BRA-AL00`, full base package
`BRA-LGRP1-CHN 207.0.0.111(SP10)` (marketed `7.0.0.111`). This supersedes
the earlier bounded finding that no version-7 donor route had been identified.

Metadata inspection verifies model/build fields, FULL/BASE package markers,
ZIP structure and a component table whose extents close exactly at the declared
`update.bin` size. Acquisition of the selected BASE package has now completed:
the computed SHA-256 over all **6,951,202,460 bytes** matches the advertised
value. `update.bin` size/CRC32 and all seven selected image digests also passed.
The public [extraction receipt](../provenance/hmos7-donor-extraction.json)
records the independently computed values and source offsets; the complete
archive was streamed rather than retained. Auxiliary and alternative package
hashes below remain advertised values until separately acquired.
Neither matching a digest nor an HTTPS response establishes signature trust,
redistribution permission, Tapas bootability or working hardware drivers.

Official Huawei context:

- Product: https://consumer.huawei.com/cn/harmonyos-7/
- Upgrade instructions: https://consumer.huawei.com/cn/support/content/zh-cn16116389/
- Supported models (includes Mate 60/60 Pro):
  https://consumer.huawei.com/cn/support/harmonyos/models-7/

Public discovery source: `SimomYung/unpack_huawei_package`, commit
`9f1469949edea230a961b62ebb02b9b2566845ce` (2026-11-23), README's HarmonyOS 7
section. Its URLs were candidates; the observations below were obtained directly
from the Huawei CDN. Its catalog calls the packages untested.

## Selected Mate 60 package

```text
https://update.dbankcdn.com/download/data/pub_13/HWHOTA_hota_900_9/e6/v3/08oAwLtsRE2HVy4eYFB0AA/full/update_full_base.zip
```

| Field | Observed value |
|---|---|
| Archive bytes | 6,951,202,460 (~6.95 GB / 6.47 GiB) |
| SHA-256 advertised | `cc9602470e03cfae71302ff2c785c62fa63a0cc6e69ab5d323003f85288bfc69` |
| SHA-256 computed over complete BASE ZIP | `cc9602470e03cfae71302ff2c785c62fa63a0cc6e69ab5d323003f85288bfc69` |
| Model, from `packageinfo.mbn` | `BRA-AL00` |
| Version code | `20700111` |
| `VERSION.mbn` | `BRA-LGRP1-CHN 207.0.0.111(SP10)` |
| `update.tag` | `PKG_TYPE=BASE`, `PKG_DATA_TYPE=FULL` |
| Filelist `selfVersion` | `70010` |
| ZIP ETag | `"cd1f8a173ac7c848080c80e27f67c86a-67"` |
| Last-Modified | `2026-10-24 01:56:04 GMT` |
| Filelist SHA-256, computed | `5d3adf54843f83fdc3a13bc4f65e15946c848680433251aaca4f79d5c3dcf8ae` |

Filelist URL is the same directory with `filelist.xml` in place of the ZIP.
`versioninfo_for_ota.json` is named there but returned HTTP 404 at its sibling
URL during this inspection; the identity finding instead uses actual ZIP members.

Complete ZIP member inventory, with compressed and uncompressed byte counts:

| Member | Compression | Compressed | Uncompressed |
|---|---|---:|---:|
| `packageinfo.mbn` | DEFLATE | 89 | 91 |
| `package_info` | DEFLATE | 89 | 91 |
| `BOARDID_LIST.mbn` | DEFLATE | 73 | 210 |
| `sec_xloader_header` | DEFLATE | 3,176 | 8,192 |
| `sec_thee_header` | DEFLATE | 3,179 | 8,192 |
| `permission_hash.bin` | DEFLATE | 813 | 854 |
| `permission_hash.json` | DEFLATE | 87 | 100 |
| `VERSION.mbn` | DEFLATE | 31 | 31 |
| `update.tag` | DEFLATE | 45 | 53 |
| `ptable.img` | DEFLATE | 2,317 | 200,704 |
| `build_tools.zip` | DEFLATE | 3,379,645 | 3,383,699 |
| `board_list` | DEFLATE | 19 | 24 |
| `update.bin` | DEFLATE | 6,947,809,102 | 8,325,460,614 |

There is no `UPDATE.APP` and no standalone `system.img` ZIP entry. Images are
concatenated inside `update.bin`. The embedded `build_tools.zip` is inventoried
only; it is not extracted or executed by this project's tooling.

`update.bin` local ZIP header starts at archive offset 3,390,094; its compressed
payload begins at 3,390,154. Its directory CRC32 is decimal `1995450573`.

## Component table and bounded streaming plan

The inspected L2 package has 52 records of 87 bytes. The table length at offset
178 is 4,524 bytes. The signature TLV type is 8, signature size 2,301 bytes,
and component payload starts at uncompressed `update.bin` offset 7,027. All
component lengths sum to the exact declared end, 8,325,460,614 bytes.

| Selected image | Offset in uncompressed `update.bin` | Bytes |
|---|---:|---:|
| `ramdisk` | 359,529,400 | 4,194,304 |
| `patch` | 523,010,694 | 28,672 |
| `system` | 523,039,366 | 4,135,227,392 |
| `chip_prod` | 4,664,558,214 | 714,874,880 |
| `sys_prod` | 5,379,433,094 | 2,038,673,408 |
| `vendor` | 7,418,106,502 | 892,604,416 |
| `cust` | 8,310,710,918 | 6,361,088 |

Selected image total: **7,791,964,160 bytes** (~7.26 GiB). Retaining both the
ZIP and complete `update.bin` unnecessarily adds about 15.28 GB before images.
One sequential HTTP stream can hash all archive bytes while inflating the
single DEFLATE member and routing only the selected intervals to disk. Arbitrary
partition seeking inside this DEFLATE stream requires a prior decompression
index; HTTP Range support alone does not provide it.

Use the independent streaming implementation:

```sh
python3 -B -m unittest discover -s tests -p test_donor_stream.py -v
python3 -B tools/donor_stream.py --inspect-only
python3 -u -B tools/donor_stream.py --output local/donor-mate60-hmos7
```

Only the third command acquires the multi-GB stream. It verifies selected image
digests, update.bin size/CRC32, and the **entire ZIP SHA-256 including leading
and trailing non-payload archive bytes**. A live connection failure reconnects
with the next byte range while retaining hash/deflate state. Process-restart
resume is not claimed. Partial outputs remain `.img.part`; final images are
published after the complete package hash passes. Nonempty outputs are refused.
This acquisition finished successfully. Do not repeat it into an existing
output directory. The output report separates advertised/computed SHA,
verification and runtime claims. `local/` is ignored; firmware must remain
outside Git history.

The subsequent read-only filesystem and init analysis is recorded in
[observed donor contracts](donor-abi.md). Selected image acquisition is complete;
signature authenticity, complete auxiliary assembly and Tapas compatibility
remain separate work.

The parser uses explicit little-endian sizes and bounded buffers. Official
OpenHarmony packaging source defines record +47/+51 as **two u32 values**
(`size`, `original_size`) and +55..+86 as SHA-256. They are not one universal
u64 size or GUID fields. This donor's selected records are type 0, original
size zero. The generic package header still embeds `OpenHarmony 3.2.6.1` and a
2021 timestamp; these packaging fields do not identify the commercial OS release.

Format reference:
https://github.com/openharmony/update_packaging_tools/blob/bc216e95ea11ecd1c057ab66db9f0dd1d39f0865/create_update_package.py

`SimomYung/unpack_huawei_package` has no top-level license at the inspected pin;
its extractor was read for research, not copied or executed. Sweet's independently
licensed `lib/hwota.py` is an Apache-2.0 reference but is not used unchanged: its
digest mismatch is only a warning, whereas this tool fails the extraction.

## Matching auxiliary packages

These sibling package filelists were fetched and their directories inspected.
Their full archive hashes are advertised values until a complete stream verifies
them. They are not required for the first base-image ABI inventory.

| Package | Archive bytes | Advertised SHA-256 |
|---|---:|---|
| Mate 60 CUST | 11,174 | `d335f7c74608249e686133ec9f73f6e64394f1006457fa846e7041a1af46e7c9` |
| Mate 60 PRELOAD R5 | 589,503,731 | `8a3f371f4339979d2d2311cd438761bb95a47b941c9ebce652a95f620d0532c8` |

```text
https://update.dbankcdn.com/download/data/pub_13/HWHOTA_hota_900_9/9a/v3/LeHNrGgXSCOWMX8xytkncw/full/update_full_cust_BRA-AL00_all_cn.zip
https://update.dbankcdn.com/download/data/pub_13/HWHOTA_hota_900_9/bf/v3/Hy3gZckzTaS9HTP7guuGUQ/full/update_full_preload_BRA-AL00_all_cn_R5.zip
```

PRELOAD's `update.bin` is DEFLATE, compressed 589,499,780 bytes, uncompressed
645,561,285 bytes. Four components include `preload`, size 645,558,272 bytes,
offset 3,013, advertised component digest
`0cafac11929876c450bfebc65aaa1726dfae8d6e442cc5ae807d5b29cd3c38bb`.
CUST's `update.bin` contains metadata and a 32,768-byte `version` component.
Neither the inspected base nor these auxiliary tables has `anco_hmos`. Do not
invent it based on a different HarmonyOS 7 device's partition layout.

## Additional verified phone candidate

Mate 60 Pro family `ALN-AL00;ALN-AL80;ALN-AL10;ALN-AL10P`, FULL BASE,
`ALN-LGRP1-CHN 207.0.0.111(SP10)`, version code `20700111`:

```text
https://update.dbankcdn.com/download/data/pub_13/HWHOTA_hota_900_9/3f/v3/xAppe3AxQWuxIqFz-ff8fg/full/update_full_base.zip
```

Archive size: 7,153,778,561 bytes. SHA-256 advertised:
`d9aae6015d861026ac61b9db2e08da23a1611a864971d65d1d6bf08f0075a8c4`.
Range-read ZIP metadata verifies FULL/BASE/model/version markers. Its single
`update.bin` expands from 7,144,116,764 to 8,557,835,580 bytes. This is an
alternative, not a reason to download duplicate multi-GB donors initially.

## Supplied source references rechecked

| Repository | Current inspected commit | Donor relevance |
|---|---|---|
| `tsryzenstech/hmos2sweet` | `1be080c325fee50622d4fdbd996e1dc96717feba` | Shipped catalog still has one HMOS5.1 Pura70 donor; downloader scans Simom's public README but rejects non-ADY models. |
| `furangelz/hmos2lemonadep` | `caa249573213fc145e83dd1753daf40434aa7b78` | HMOS5.1 adaptation reference; no tested HMOS7 build. |
| `palazik/hmos5dodge` | `9c2305f873da8705c1c0a25e9d659198369a3d43` | HMOS5 phone port; no HMOS7 donor integration. |

The original downloader's public-README scan led to the concrete version-7
candidate. Its Pura70-only acceptance is a tool restriction, not evidence that
Mate60 version-7 full packages are unavailable. No update-service credentials,
signed-device requests or private catalog access were needed for this route.
