# Scoped Tapas GPIO vibrator compile candidate

Prepared 2026-12-07 for the commercial HarmonyOS 7 / Linux 6.18 port.
This route targets only the stock `leds-qpnp-vibrator-ldo-tz.ko` entry. It
does not establish device haptics operation, a HarmonyOS haptics service, or
completion of the other driver requirements. No phone operation is involved.

## Source and interface identity

`patches/haptics/source.json` records these independent identities:

| Input | Identity |
| --- | --- |
| MiCode donor | `345999da0be9cd37afdf87b15449d30b585a7091`, `drivers/leds/leds-qpnp-vibrator-ldo-tz.c`, SHA-256 `efe5b9bee02c1fef9dde3f31f8dcc0701aed2494dd1b27d4a30ac16684debbb1` |
| Carried integration source | Integration `1f827a7e2a48521534a1e8eccf115a56d91b0246`, `patches/tapas-extra/leds-qpnp-vibrator-ldo-tz.c`, SHA-256 `9700f69f0b97e243146f7b4004dc8620a4f7d5a88b59f6e98564495860874d12` |
| Reviewed scoped patch | `patches/haptics/0001-tapas-gpio-lifetime-and-errors.patch`; exact SHA-256 in the manifest |
| Patched source | SHA-256 `f1186635bbd5940e767aa72ba4dcbc0e9ec5bd61c43960b52d5597cf0e00943b` |
| Kernel interfaces | ACK `ff4a6c3bb0f471a9dd186293a47b62c83829b97d` (6.18.32); individual source/header hashes in the manifest |

The carried source already adds the explicit platform-device include,
replaces the removed `of_get_named_gpio_flags` call with `of_get_named_gpio`,
and uses the void platform remove callback. These match the exact ACK
`include/linux/platform_device.h` and `include/linux/of_gpio.h`, rather than
a replacement compatibility header. The donor fetched GPIO flags but never
used them; the existing raw high/low behavior is preserved.

The additional patch includes PM/allocation declarations explicitly, keeps
the GPIO number signed, preserves lookup errors including deferred probe,
requests the actual GPIO initially low, and returns GPIO-direction errors
from brightness and suspend. The software brightness state changes only on
successful GPIO operations. Remove and failed sysfs setup unregister the
managed LED before destroying its lock. Remove also attempts to switch the
GPIO off and reports any error through the real device log.

Regmap, overdrive and timer code remain disabled. The retained `vmax_mv`
attribute only stores a value; it does not implement voltage control. The
registration message describes the active GPIO implementation accordingly.
The reference DTBO45 compatible/status evidence remains described in
`docs/vendor-coverage-gaps.md`; it is separate from physical-unit validation.

## Build route

`tools/kernel_stack.py` generates the source by applying the reviewed patch
to the hash-checked carried file in a separate integration overlay. The
overlay key includes the helper, manifest, patch and carried source hashes.
Every generated haptics input is also included in the overlay reuse drift
check. The pinned submodule and its broad `tapas-extra/Kbuild` stay untouched.

For both baseline and native-interface vendor expansion:

1. The existing Gate 4 runs and resets/prepares the GKI and SoC source.
2. The generated vendor script runs `hmos_haptics_build.py prepare` before
   the stock selector. It checks ACK HEAD and the actual GPIO, LED,
   platform-device and OF-GPIO interface headers against their recorded
   hashes. It requires the already compiled GKI `.config` and nonempty
   `Module.symvers`. `MODULES`, `GPIOLIB`, `GPIOLIB_LEGACY`, `OF`, `OF_GPIO`
   and `NEW_LEDS` must be built in, and `LEDS_CLASS` must be built in or a
   module. These are checked in the real kernel config; vendor preprocessor
   definitions cannot substitute for missing kernel support.
3. Only `soc/hmos-haptics/leds-qpnp-vibrator-ldo-tz.c` and one `modules.bzl`
   registration are staged. The normal stock selector must select its exact
   registry target. No aliases or coverage exemptions are introduced, and
   neither excluded thermal nor WALT policy code is enabled.
4. The unchanged SoC generator evaluates the existing vendor fragments on
   the GKI config and passes the real source to Kbuild and modpost. The
   late charger fragment remains last. The haptics entry adds no private
   includes/dependencies and explicitly restores `-Werror`,
   `-Wmissing-prototypes` and `-Wmissing-declarations` for its source after
   the generic vendor generator's warning relaxations.
5. Output verification requires the vendor Kbuild/modpost invocation to
   succeed, a real ELF64 little-endian AArch64 relocatable module, the exact
   module identity, expected OF compatible alias, dependency metadata and
   vermagic release matching the compiled GKI. Missing/invalid output fails
   the step. Existing vendor build failures retain their original exit code.
   The existing coverage command still runs after a compiler/output failure.

The per-object flag scope was checked against exact ACK `scripts/Makefile.lib`
(SHA-256 `198ccb29c5fa0008ac0d242b3c5dfcbce322099a51cd6ef516578684f4257d44`).
Its `target-stem` preserves the nested path relative to `$(obj)`. A GNU Make
fixture using those actual rules and the generated Kbuild applied the strict
flags to the haptics object after generic flags; an unprototyped test function
failed there while an unrelated object compiled. This verifies flag scope,
not the driver's compatibility with kernel headers. The retained fixture is
under `work/haptics-port/kbuild-flags-check/`.

The entry point remains:

```sh
python3 tools/hmos.py kernel vendor-modules --build-root /srv/tapas-build
```

Use the existing baseline workflow's `vendor-modules` or `full` scope for
the supported x86-64 compiler environment. `--native-abi` additionally
selects the native-interface candidate and its independent precompile gate;
it does not change haptics into an ABI/runtime claim.

## Receipts, artifacts and validation boundary

The route writes `BUILD_ROOT/haptics-source-receipt.json` after successful
staging, including all source identities and the actual GKI config/symbol
table hashes. It writes `BUILD_ROOT/haptics-build-result.json` after the
compiler returns, including success or the actual validation error, vendor
exit code, and, on success, module SHA-256 and modinfo. Both are collected
by the existing root-JSON artifact collector. `k618/soc-build.log` retains
the real compiler/modpost errors; no substitute success log is generated.
Old receipts and the previous exact `.ko` are removed before the relevant
attempt so they cannot count as fresh compiler evidence.

The actual output is `k618/soc/leds-qpnp-vibrator-ldo-tz.ko`, within the
existing final module archive and strict `current_coverage` search root.
A positive source receipt is only a staging result. A passing build result
would still need reconciliation against the uploaded final archive and
would close at most this one stock entry. Every runtime flag remains false.

`tests/test_haptics_build.py` exercises source/patch checksums, generated
input drift, actual stock-selector/registry-to-Kbuild generation, missing
kernel dependencies, output metadata rejection, and vendor-shell ordering
and failure propagation. A host C fixture uses `-Wall -Wextra -Werror` to
execute the actual patched active function bodies with injected GPIO errors,
testing lookup, brightness state and suspend error behavior. Its API test
doubles never ship in the overlay. Synthetic ELF fixtures test the parser.
Neither fixture is evidence that the module compiled against ACK headers.

## Actual baseline compiler result — 2026-12-07

Run [47769962776](https://github.com/zaneeeene/android_kernel_xiaomi_tapas_hmos7/actions/runs/47769962776)
at project commit `7e6079b03f34e6e0cc00949f60241be33b5118d2` completed the
vendor Kbuild/modpost stage with exit zero. Its haptics receipt records
`module-built-runtime-unverified`. The overall audio workflow subsequently
failed in audio configuration preflight, before any audio make invocation;
that failure does not erase this completed vendor/module result.

The artifact was downloaded once and all 41 checksums passed. The actual
`k618/soc/leds-qpnp-vibrator-ldo-tz.ko` was independently read from
`rebuilt-modules.tar.gz`: 229,704 bytes, SHA-256
`ac7629a216800e7a4d83dcc27307d8eed3199bd202d57fb36a30aaabcea8ea73`.
Its real ELF64 little-endian AArch64 relocatable identity, module name,
`qcom,qpnp-vibrator-ldo-tz` OF alias, empty module dependency list, and vermagic
release `6.18.32-4k-gff4a6c3bb0f4-dirty` agree with the compiler receipt.
The retained module archive SHA-256 is
`a19f2171de7377999549df9edda949d638507261843e24aa0cb746327fd83c1c`.
Artifact identity and expiry are recorded in [build-failures.md](build-failures.md).

The vendor-only coverage report now covers 142 of 238 stock occurrences and
leaves 96 missing. This scope does not compile display/KGSL, so it is not a
replacement for the older full-scope coverage result. No archive across
separate runs is merged or relabeled as a completed full build.

The grouped haptics/RTC driver row records **partial baseline compiler
coverage** for this vibrator only. RTC, GPIO behavior, module loading,
HarmonyOS haptics HDI integration and physical Tapas operation remain
unverified. No device or power-control operation was performed.
