# Baseline module CRC and provider-selection review

Read-only investigation, 2026-12-07. This is static metadata evidence, not
module loading, full ABI closure, HarmonyOS 7 interoperability or Tapas runtime.
It does not change any coverage exception or select a boot payload.

## Retained baseline and actual format

The original full baseline artifact from run `47759755122` contains 394 module
paths, GKI configuration, and GKI `Module.symvers`. Its module archive SHA-256
is `50e4d7dd8528e57ca8d2bdccc0ef77fdceb0d2478cb5c7234b9c1d6cf4f4b3d6`;
the GKI symbol table SHA-256 is
`9b0eaecfd393bb8016b29792939a57629e64b20e9c2c68462492dcd24fbb8da2`.
The retained configuration enables MODVERSIONS, BASIC_MODVERSIONS,
EXTENDED_MODVERSIONS and GENDWARFKSYMS. Inspection used that actual
configuration and exact ACK `ff4a6c3bb0f471a9dd186293a47b62c83829b97d` sources:

- [Module version checking](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/kernel/module/version.c)
- [Basic metadata structure](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/include/linux/module.h)
- [Module name extent](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/include/linux/moduleparam.h)
- [Metadata producer](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/scripts/mod/modpost.c)
- [Kbuild module documentation](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/Documentation/kbuild/modules.rst)

On this ARM64 build, a basic record is an eight-byte unsigned CRC storage
field plus 56 name bytes. Extended metadata uses parallel u32 CRC entries and
NUL-terminated names. The producer adds a final implicit string terminator;
the loader iterates the CRC count. The loader prioritizes extended metadata
when present. A checker must not silently ignore those sections and inspect
only release strings or truncated basic names.

## Observed comparisons and their limits

The new inspection validated ELF bounds/type/architecture and symbol/string
tables, decoded both version formats, and compared imports with the retained
19,201-row GKI export table. Across all 394 paths:

| Observation | Count |
| --- | ---: |
| Imported version records | 20,265 |
| Comparisons with a known GKI provider | 19,507 |
| CRC equality with that GKI provider | 19,390 |
| Different CRC from that GKI provider | 117 |
| Importing modules with such differences | 19 |
| Distinct symbols whose external provider is missing from the retained table | 470 |
| References to those external symbols | 758 |
| Strong undefined symbols lacking version metadata | 0 |

Every basic/extended pair agrees for names supported by the basic format.
The 117 differences all concern **modular** GKI providers, not `vmlinux`:
QMI helpers (51), clock core (36), remoteproc common (13), Q6V5 (7), SCM (4),
GLINK (3), MDT loader (2), and ICE (1).

These are not 117 automatically proven load failures. The archive also
contains downstream SoC providers for these families. For example, it has both
GKI and SoC `qmi_helpers.ko`, and both `qcom_common.ko` and the separately named
SoC `rproc_qcom_common.ko`. They must not be treated as interchangeable merely
because names or related symbols resemble each other. Matching an import to
one table does not establish that its provider is the one actually selected
for loading. All archived alternatives are not a coherent load set by default.

The newer artifact `47769962776` retains its final SoC `Module.symvers` as
well. As a **cross-run diagnostic only**, 116 of the earlier 117 different
references exactly match the later SoC table, one provider is absent from that
final table, and none has a different CRC there. This supports the alternative-
provider explanation; it does not pair binaries across runs or close the old
artifact's unavailable SoC symbol evidence. A final symbol table may also
cover a narrower stage than every `.ko` left by preceding stages.

## Required next checks

A packaging/load plan must explicitly select the real provider for each
required module, check its namespace/license/dependency requirements, compare
all imported CRCs against that same-build selected set, and reject conflicting
exports or required providers that are absent. Generic and downstream providers
cannot both be accepted solely by architecture or vermagic. Runtime then
needs its own load/boot evidence; static CRC equality is still insufficient.
No CRC or kernel configuration was changed, no version check was disabled,
and no module binary was patched in this investigation.

The one-pass scripts, pinned input receipts and detailed comparisons are
retained locally under ignored `work/module-abi-audit/`:
`audit-gki-crcs.py`, `47759755122-gki-crcs.json`, `ack-inputs.json`, and
`alternative-provider-comparison.json`. The earlier 394-module ELF/release
result remains valid for its stated limited scope. Complete CRC/provider
closure and full-vendor coverage remain unverified.

The subsequent [explicit metadata audit](module-abi-audit.md) implements a
read-only check for a caller-selected load set from one checksum-indexed build
artifact. It checks actual module export metadata and selected-provider CRC,
namespace/license and dependency closure. Its passing small same-run examples
do not constitute a complete Tapas load set or an executed module-load test.
