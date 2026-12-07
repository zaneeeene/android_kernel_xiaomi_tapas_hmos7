# Reviewed Bengal audio mixer source port

The pinned source supports a narrow mixer port without a global type alias
or a count-discarding compatibility macro. Two reviewed patches live in
`patches/audio/`, with exact input/output hashes and source references in
`patches/audio/series.json`. That record retains the original inactive review
snapshot. The current `active-series.json` selects their identical bytes for
`tools/audio_build.py`, which verifies the complete source readback. They
still need an actual successful kernel compile and hardware evidence. Earlier
build attempts, including the diagnostic run `47783780352`, did not apply them.

The patches preserve the selected source's current advertised ranges,
including the unresolved mismatch between RX coefficient metadata and its
register implementation. They do not establish a completed audio driver or
HarmonyOS 7 audio/HDI service.

## Pinned evidence and selection scope

The module source is OPlus SM6225 commit
`c984ff8cfa146433289d8a3f26bd10bdc4192cf8`, under
`vendor/qcom/opensource/audio-kernel`. The downstream ALSA comparison uses
OPlus kernel commit `a2135df2260088d4177f8298498e9300de0fdc10`; the target is
ACK `ff4a6c3bb0f471a9dd186293a47b62c83829b97d` (6.18.32).

The review fetched all **390** C, header, configuration and Kbuild blobs in
the complete inventoried audio subtree and checked every file against its
Git blob ID. Searches found the relevant type/macro/info tokens in 24 source
files. In the existing external Khaje/Bengal selection, five of those files
belong to the selected Bolero VA/TX/RX or WCD937x modules. This is static
source selection, not a claim that every variant control is registered on
the phone.

| Selected source | Scalar constructors using reviewed handlers | Actual multi-value constructors |
| --- | ---: | ---: |
| `asoc/codecs/bolero/va-macro.c` | 42 across alternative capture-mixer arrays | 0 |
| `asoc/codecs/bolero/tx-macro.c` | 36 across alternative capture-mixer arrays | 0 |
| `asoc/codecs/bolero/rx-macro.c` | 12: two companders and ten IIR enable switches | 10 IIR-band controls |
| `asoc/codecs/wcd937x/wcd937x.c` | 2 compander switches | 0 |
| `asoc/codecs/wcd937x/wcd937x-mbhc.c` | 2 impedance controls | 0 |

The other token-containing files are for AQT1000, WCD9335/934x/938x,
LPASS/WSA macro variants, HDMI, CC, Rouleur, Holi or QCS405. Their relevant
configuration selectors are absent, or their directory is outside the
external root traversal. In particular, the root Kbuild does not traverse
Rouleur in this mode despite Bengal's configuration containing Rouleur
options. This review does not enable those families or claim their casts
are repaired.

Selection is corroborated by the pinned
[root Kbuild](https://github.com/oppo-source/android_kernel_modules_and_devicetree_oppo_sm6225/blob/c984ff8cfa146433289d8a3f26bd10bdc4192cf8/vendor/qcom/opensource/audio-kernel/Kbuild),
[Bengal configuration](https://github.com/oppo-source/android_kernel_modules_and_devicetree_oppo_sm6225/blob/c984ff8cfa146433289d8a3f26bd10bdc4192cf8/vendor/qcom/opensource/audio-kernel/config/bengalauto.conf),
[Bolero Kbuild](https://github.com/oppo-source/android_kernel_modules_and_devicetree_oppo_sm6225/blob/c984ff8cfa146433289d8a3f26bd10bdc4192cf8/vendor/qcom/opensource/audio-kernel/asoc/codecs/bolero/Kbuild#L85-L106)
and
[WCD937x Kbuild](https://github.com/oppo-source/android_kernel_modules_and_devicetree_oppo_sm6225/blob/c984ff8cfa146433289d8a3f26bd10bdc4192cf8/vendor/qcom/opensource/audio-kernel/asoc/codecs/wcd937x/Kbuild).

The ignored evidence directory `work/tapas-audio-mixer/` retains the complete
source receipt, `selected-control-audit.json` with all 94 scalar constructor
locations, clean patch-application copies, and the separate pinned ALSA
review manifest. The tracked series receipt retains primary URLs/hashes so
the review is not dependent on those local copies being available later.

## Scalar private data: use its actual type

The downstream `SOC_SINGLE_EXT` constructor stores an ordinary
`soc_mixer_control`. Several selected callbacks instead cast it to the
distinct downstream multi-control type. With the declarations' 32-bit
integer members, the relevant offsets are:

| Field | Ordinary downstream / ACK control | Downstream multi control |
| --- | ---: | ---: |
| `reg` | 12 | 16 |
| `rreg` | 16 | 20 |
| `shift` | 20 | 24 |
| `rshift` | 24 | 28 |
| `count` | absent | 12 |

Consequently, a scalar callback reading multi `shift` actually reads the
ordinary descriptor's `rshift`; a multi `reg` read reaches ordinary `rreg`.
These single constructors deliberately duplicate their left/right fields,
which explains why those selected accesses can appear to work. It does not
make the structures interchangeable. ACK adds `num_channels` later in its
ordinary structure but does not move the above fields. See the downstream
[constructor and types](https://github.com/oppo-source/android_kernel_common_oppo_sm6225/blob/a2135df2260088d4177f8298498e9300de0fdc10/include/sound/soc.h#L223-L250)
and ACK
[mixer structure](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/include/sound/soc.h#1232).

Patch 1 changes exactly **20 type occurrences in 11 callbacks** to the
ordinary kernel type. It preserves all control constructors, selector
values, DAPM power updates, register operations, state updates, and return
paths. It covers VA/TX capture mixers, RX companders/IIR enable switches,
WCD937x companders and WCD937x headphone impedance selection. It does not
define a global `soc_multi_mixer_control` alias.

## RX IIR bands: five values in one control element

The ten RX controls are the two IIRs times five bands. Unlike the scalar
controls above, their downstream constructor really allocates a multi-value
descriptor. Its info callback uses the declared count; for these exact
instances the contract is INTEGER, **five values**, minimum 0, maximum 255.
Both get and put callbacks consume values `[0]` through `[4]`. See
[RX constructors and handlers](https://github.com/oppo-source/android_kernel_modules_and_devicetree_oppo_sm6225/blob/c984ff8cfa146433289d8a3f26bd10bdc4192cf8/vendor/qcom/opensource/audio-kernel/asoc/codecs/bolero/rx-macro.c#L2925-L3043)
and the downstream
[multi-value info implementation](https://github.com/oppo-source/android_kernel_common_oppo_sm6225/blob/a2135df2260088d4177f8298498e9300de0fdc10/sound/soc/soc-core.c#L3205-L3235).

ACK `snd_soc_info_volsw` reports one or two values from ordinary stereo
field relationships. It does not use `num_channels` to implement an
arbitrary five-value control. Giving it the generic compatibility macro's
ordinary descriptor therefore drops this contract. Setting
`snd_kcontrol_new.count=5` is also wrong: that field creates five control
elements rather than five values in one element. See ACK
[ASoC info](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/sound/soc/soc-ops.c#209)
and
[control construction](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/sound/core/control.c#271).

Patch 2 uses a small RX-private descriptor containing only the IIR and band
selectors. A local constructor binds the existing register get/put
callbacks; only their private selector type/field names change. A real
local info callback reports the pinned five-value integer contract. The
coefficient-loop bound and metadata count share the same constant, with a
compile-time check against the actual ALSA value array capacity. The ten
names and selectors are unchanged. There is no new exported kernel symbol
or replacement for the global downstream macro/type.

The control template leaves its element count unset, so ALSA creates one
element. Explicit READWRITE access matches the original zero-access
default for these controls. The info callback does not write `access`,
disable validation, or perform an I/O operation. Its success return means
that it supplied metadata; the actual coefficient read/write callbacks and
their existing error behavior are retained.

Count loss has observable consequences even before hardware semantics are
resolved. In ACK's debug checking, a get that writes beyond the declared
value extent is rejected. With input validation enabled, write ranges are
checked only for the number of values the info callback declares. Reporting
one while consuming five therefore understates both the userspace ABI and
the validation extent. These are separate kernel options, not reasons to
turn checking off. See ACK
[read/value validation](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/sound/core/control.c#1069)
and
[write validation](https://android.googlesource.com/kernel/common/+/ff4a6c3bb0f471a9dd186293a47b62c83829b97d/sound/core/control.c#1284).

## Range and runtime conflicts remain open

The RX constructors advertise maximum 255, but the existing register
helpers assemble five 30-bit coefficient words and write each word as four
bytes with the top two bits masked. The put path also caches those bytes.
The selected adapter preserves 255; silently widening the range to
`0x3fffffff` would invent a userspace contract. Reference coefficient data,
the actual mixer userspace behavior and hardware readback are needed to
settle that discrepancy. Strict range checking can still reject values
that the existing register implementation can represent. See the pinned
[coefficient helpers](https://github.com/oppo-source/android_kernel_modules_and_devicetree_oppo_sm6225/blob/c984ff8cfa146433289d8a3f26bd10bdc4192cf8/vendor/qcom/opensource/audio-kernel/asoc/codecs/bolero/rx-macro.c#L2879-L3043).

The WCD937x impedance constructors also pass `UINT_MAX` into a signed `int`
maximum field. That conversion and the resulting advertised signed range
are a separate pre-existing ABI hazard. The scalar type correction changes
only left/right selector access; it does not guess a new impedance range,
change read-only callback behavior, or claim that range validation already
passes. See the pinned
[impedance controls](https://github.com/oppo-source/android_kernel_modules_and_devicetree_oppo_sm6225/blob/c984ff8cfa146433289d8a3f26bd10bdc4192cf8/vendor/qcom/opensource/audio-kernel/asoc/codecs/wcd937x/wcd937x-mbhc.c#L884-L920).

Existing handlers sometimes return zero after state changes or ignore
underlying register-operation results. This series does not add fake
success returns, but neither does it certify or repair all pre-existing
notification/error-propagation behavior. Those issues, other 6.18 audio API
errors, DSP firmware and physical routing remain independent work.

## Primary file identities and verification

Full SHA-256 values, original Git blob IDs, post-patch identities, patch
digests, primary URLs and the list of affected callbacks are in
`patches/audio/series.json`. The original selected driver hashes are:

| Source suffix | SHA-256 |
| --- | --- |
| `bolero/va-macro.c` | `dc5d77d88e7ad9c5be9179b0ddcae80aab937d8074e8c6d0adb29a16c0983365` |
| `bolero/tx-macro.c` | `d332af62eb9fbaaccc39479699b4e10e957b6afba663021b417d33aafd859c9f` |
| `bolero/rx-macro.c` | `6e5938345ecab49f4e1e58a501553c1448c8c57517c50b616bbf415a82a3df58` |
| `wcd937x/wcd937x.c` | `911e2031fac9c50672c7b5c3c73ecb9204710ff231d6c55f66f2ae1a3b987e97` |
| `wcd937x/wcd937x-mbhc.c` | `ee7bca0309c3ff123a92f9e4379781932e97d743dd759f568133d444467f5cf7` |

The downstream `include/sound/soc.h` hash is
`9800fd1102c271e350495979b23a88b1ade64bb789396251ced50fff4ee77826`;
ACK's is
`159d87f58b8d603f89d5cbc17b009d64aaf3ccc315d1fb73e325286fcdf4cf3f`.
ACK `sound/soc/soc-ops.c` is
`e0f5ee34f1ec0541c6871a050040d1ec99e2ab5cb3ad11617c124c6d9da1e1ef`;
ACK `sound/core/control.c` is
`0d843d64d1f868a8b8bd25f1e59d206bfab710f512910f4e0efb6a87937782b7`.

Both serialized patches pass `git apply --check --whitespace=error-all`
against fresh copies of the pinned sources; applying them reproduces the
recorded output hashes. `tests/test_audio_mixer.py` checks the inactive
manifest, exact scalar type-only changes, all ten constructor identities,
and the actual new metadata helper compiled against explicit host-only
field scaffolding. It checks capacity rejection, five values, unchanged
access ownership, callback binding and one control element. Its callback
placeholders reject operations and are never part of a kernel patch.

Those host checks are not a kernel compile, modpost, ioctl compatibility
test, hardware run or HarmonyOS audio proof. Integration requires explicit
source/hash gating in the build tool followed by fresh compiler evidence.
Runtime acceptance additionally needs the native service contract,
coefficient/range resolution, correct notifications/error propagation and
physical codec/DSP/routing tests. The current 25-module coverage gate and
all other missing-driver requirements stay intact.
