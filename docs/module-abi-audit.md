# Explicit module-provider metadata audit

`tools/module_abi.py` is a read-only static gate for an **explicitly selected**
module set from one retained build artifact. It never builds, patches, loads,
extracts or executes a module. It is not wired into the build/publishing path.
The product remains the incomplete commercial HarmonyOS 7 port for Tapas.

The earlier [provider investigation](module-abi-provider-review.md) found why
comparing every archived module against every GKI provider is insufficient:
the archive contains genuine alternative GKI and downstream providers. This
tool does not automatically select between them or combine historical builds.

## Selection and provenance

Run it with a JSON selection file:

```sh
python3 -B tools/module_abi.py /absolute/path/to/selection.json
```

The report is JSON on stdout. Exit status 0 means the declared static metadata
checks passed for this explicit set. Status 2 means failed closure or rejected
input. Redirect stdout to a new report path if desired; the tool itself writes
no file. A rejected input cannot become a partial success result.

The selection has this schema. Replace the example path and checksum with the
actual retained artifact directory and SHA-256 of its `SHA256SUMS` file:

```json
{
  "schema": 1,
  "ack_commit": "ff4a6c3bb0f471a9dd186293a47b62c83829b97d",
  "artifact_root": "/absolute/path/to/one/artifact",
  "artifact_index_sha256": "<actual 64-character SHA-256 of SHA256SUMS>",
  "origin": {
    "run_id": "47777247285",
    "commit": "41142594abbefaba3aa2e9a47c0549849b0a3213",
    "repository": "zaneeeene/android_kernel_xiaomi_tapas_hmos7"
  },
  "kernel": {
    "image": "build/k618/out-gki/arch/arm64/boot/Image",
    "config": "build/k618/out-gki/.config",
    "release": "build/k618/out-gki/include/config/kernel.release",
    "symvers": "build/k618/out-gki/Module.symvers",
    "vermagic": "6.18.32-4k-gff4a6c3bb0f4-dirty SMP preempt mod_unload modversions aarch64"
  },
  "module_archive": "rebuilt-modules.tar.gz",
  "modules": [
    {
      "path": "k618/soc/leds-qpnp-vibrator-ldo-tz.ko",
      "symvers": "build/k618/soc/Module.symvers",
      "owner": "leds-qpnp-vibrator-ldo-tz"
    }
  ]
}
```

`artifact_root` may also be relative to the selection file's directory. Every
input within it uses a safe relative path. The kernel inputs, each selected
symbol table, the module archive and `run-scope.json` must be present in that
one artifact's checksum index and must match their indexed bytes. The origin's
run ID, commit and repository must match `run-scope.json` exactly. There is no
second artifact-root parameter and no foreign-file exception. Duplicate JSON
keys, unsafe/duplicate checksum paths and symlink components are rejected.
Only the inputs actually used by the audit are hashed; the report does not
claim to reverify every unrelated artifact file.

`vermagic` is an explicit expected full string. It must start with the actual
selected kernel release and must match every selected module, including the
remaining flags. It is a caller selection, not a guessed value derived from
an arbitrary first module. `owner` is the exact identity in that selected
`Module.symvers`; it is not inferred by searching for a similar filename.
Actual `.modinfo` names must agree with the normalized archive basename and
owner basename. Two selected modules with the same actual name fail even if
they come from different archive directories.

Checksum agreement and shared artifact membership establish which selected
bytes were inspected. They do **not** independently authenticate GitHub origin
or prove that a copied symbol table was generated from the selected Image.
The report keeps `artifact_origin_independently_authenticated` and
`kernel_export_table_matched_to_Image_symbols` false. A trusted build receipt
or reconstruction of the kernel export tables is a further gate. Input files
must be quiescent; this is not an atomic snapshot of a concurrent build.

## Checked metadata

The decoder accepts uncompressed ELF64 little-endian AArch64 `ET_REL` modules
with ordinary bounded section and symbol tables. Stripped symbol tables,
extended section-index encodings, compressed metadata and other target
formats are rejected. It does not execute an external binary-analysis tool.

This strict profile requires `MODULES`, `MODVERSIONS`, `BASIC_MODVERSIONS` and
`EXTENDED_MODVERSIONS` enabled in the real selected configuration. It parses
configuration as data, rejects duplicate assignments, and changes no setting.
A nonempty protected-export list or forced module-signature configuration is
unsupported and cannot pass this profile.

For each selected module, the tool checks:

- ELF header/section/symbol/string extents, actual name, license metadata,
  complete vermagic and declared module dependencies.
- All basic version records: eight CRC-storage bytes plus 56 name bytes.
  Every eligible name/CRC must agree with its extended record. Names of 56
  bytes or more are checked in extended metadata without truncation.
- Extended u32 CRCs and their corresponding NUL-terminated names, including
  bounds, duplicates and the producer's zero trailing terminator allowance.
- Every strong undefined symbol and `module_layout` has version metadata.
  All retained version records require one selected provider with the exact
  CRC, including any versioned weak imports.
- Actual exported-symbol labels and the module's `__crc_*`, `__flags_*`,
  `__kstrtab_*` and `__kstrtabns_*` bytes. The complete selected-owner symbol
  table inventory must agree with those ELF export names, CRCs, GPL flags
  and namespaces. Missing or extra table exports fail. Exported names must
  also have a defined global/weak symbol in the actual ELF.
- Ordinary namespace imports and the exact pinned kernel's GPL-compatible
  license strings. Module-pattern namespaces and use of protected exports
  are explicitly unsupported and cannot pass. This does not implement or
  bypass the kernel's protected-export or signature enforcement.
- Declared dependency presence, equality with dependencies implied by selected
  providers and cycles. A dependency order is emitted only for a passing set;
  it is a static order, not evidence of an executed boot/load sequence.

Only `vmlinux` rows from the selected kernel table are always active. A modular
provider enters the export set only when its exact archive payload, owner and
symbol table are explicitly selected. Unselected modular rows are not fallback
providers. Conflicting selected exports fail even when their CRCs happen to
match. Strong symbols with absent providers cannot pass because some unrelated
archived alternative or a different run's table might supply them.

An unresolved weak import with no version record is reported as optional.
If such a weak symbol does have a selected provider, this profile rejects its
missing version metadata rather than silently skipping that resolved import.
Soft dependencies are unsupported and fail explicitly. These choices are
stricter than some kernel warning/taint paths; there is no force-load fallback.

The compressed module archive is hashed then streamed without extracting any
member. Links, duplicate/unsafe paths, non-module members and unsupported file
types fail. Current admission limits are 1,024 selected modules, 16,384 archive
members, 256 MiB per module, 32 MiB per decoded metadata section, a 2 GiB
compressed archive and 4 GiB aggregate member bytes. Decoded metadata and
digests are retained; previously decoded module payloads are discarded so the
audit does not retain the entire selected archive in memory. Limits are
explicit refusals, not silent truncation.

## Source authority and remaining limits

The implementation follows exact ACK
`ff4a6c3bb0f471a9dd186293a47b62c83829b97d` primary sources:

| Source | SHA-256 |
| --- | --- |
| `kernel/module/version.c` | `c42c002f1863bab48edee80ff8030dd8d56be2bb307a3a88854daf66baaa4bf8` |
| `scripts/mod/modpost.c` | `64c2a128fe0f86b7197f4a40978281b7f3cd967e5323a4045f80dc45f680e94e` |
| `include/linux/export-internal.h` | `af57957480ded381920b41bc2cddc005407731d1e42ea54a2cf2382609c9ca3e` |
| `include/linux/module_symbol.h` | `08daf7acf10d1f44bf3c6698a9ee297ced91e131000d16a018ee8461c459c02e` |
| `include/linux/license.h` | `fcd903604a4382c8913ef9c5e1779a2475248b09781a3b52e743bc066f5a6ff7` |
| `scripts/module.lds.S` | `29ffa85c8b66a558d512c97debc5fcf841d44611e26814f6288227e7d6234ec4` |

The loader prioritizes extended version metadata. The modpost producer emits
the corresponding CRC and string arrays and omits long names from the basic
format. Its generated export records carry separate CRC and flag bytes; GPL
and protected flags are bits 0 and 1 in this ACK. The checker does not assume
an older kernel's separate GPL export-section layout.

Symbol labels and metadata bytes do not establish that every relocation points
to the intended code. The tool does not interpret AArch64 relocations, emulate
initializers, validate module signatures or prove table/Image build causality.
Those facts remain false/unverified in the result. Passing a narrow selected
set does not establish a complete Tapas driver inventory, HarmonyOS 7 native
services, firmware availability, actual module loading or hardware operation.

## Validation evidence

Fifteen host tests in `tests/test_module_abi.py` construct isolated ELF and
same-artifact fixtures. They cover alternate versus conflicting providers,
identity collisions, basic/extended disagreement and long names, strong and
weak imports, CRC/export drift, namespace and license rules, unsupported
features, dependency closure/cycles, malformed ELF, unsafe archives, foreign
paths, tampering, origin/index mismatch, duplicate JSON/configuration and
read-only CLI failure behavior. The fixture payload is never executed.

Read-only checks against the single retained artifact from run `47777247285`
produced three explicit selections under ignored `work/module-abi-audit-tool/`:

| Explicit selection | Result |
| --- | --- |
| Only its GPIO vibrator module | Passed 22 selected-kernel CRC comparisons; no exported module symbols |
| Only its SoC `qmi_helpers` | Passed 38 selected-kernel CRC comparisons and verified 13 actual module exports against its own SoC table |
| Both its GKI and SoC `qmi_helpers` | Failed: one duplicate actual module identity and 13 conflicting selected exports |

The newer run's vibrator has 229,712 bytes. It is not the 229,704-byte module
from earlier run `47769962776`, and no cross-run binary/table pairing was used.
Each selection/result records its exact origin, checksum index and verified
inputs. These are static metadata examples, not a selected production load set.
No module was loaded, no phone was accessed and no driver status was promoted.
