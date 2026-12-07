# Selected Bengal ASoC API candidate for ACK 6.18

This selected source candidate addresses ASoC diagnostics from run `47783780352`. It is
not a completed kernel audio build or a runtime result. The patch changes only
asoc/msm_common.c and asoc/bengal.c. Both inputs were independently checked
against their Git blob IDs in pinned OPlus commit
c984ff8cfa146433289d8a3f26bd10bdc4192cf8. The four existing OEM scope edits and
two reviewed mixer patches affect other paths and precede this patch cleanly.
There is no shared header change, compatibility macro or warning suppression.

## Runtime identity requires a profile boundary

Downstream sound/soc/soc-core.c:508 sets rtd->num = card->num_rtd++ and its
soc.h:1086 labels this a zero-based monotonic ordinal. ACK soc-core.c:566
initially sets rtd->id the same way; its soc.h:1180 describes the same ordinal.
The candidate changes the four actual crash-state array accesses/log arguments
from num to id. It does not replace them with dai_link->id.

However, ACK soc-core.c:1246-1256 can subsequently overwrite id when a component
sets use_dai_pcm_id: no_pcm backends add be_pcm_base and other links use the
DAI-link ID. Downstream instead rewrites a local PCM-number variable, preserving
rtd->num. Therefore the rename is equivalent only for the reviewed component
profile. A scan of every one of the 418exported regular audio source/build files
finds neither use_dai_pcm_id nor be_pcm_base. The exact ACK standard dummy codec
and platform component descriptors (soc-utils.c:164-172) leave that flag clear.
These source facts support this selected Qualcomm/Bengal compile candidate;
they are not a claim that any arbitrary topology component or changed runtime
binding preserves ordinals. The actual target-device graph remains untested.

The original source also allows pcm_id == num_aud_devs in aud_dev_sysfs_store,
although the state array has exactly num_aud_devs entries. Separate selected
patch 0005 closes that bound and validates input/storage before mutation, and
guards runtime access before its indexed log. It does not establish allocation
lifetime, concurrency or dynamic runtime-ID equivalence.

## Codec access and metadata

Downstream stores copies of dai_link->num_cpus and num_codecs on the runtime
(soc-core.c:504-505). ACK removes those runtime copies. Its actual accessor
snd_soc_rtd_to_codec(rtd,n) uses dais[n + rtd->dai_link->num_cpus] and its actual
for_each_rtd_codec_dais macro tests dai_link->num_codecs. The candidate changes
the two accessor names and two count reads to these direct ACK contracts.
Eight-slot storage behavior, constructor selectors and error propagation stay
unchanged. No new type alias or global accessor shim is introduced.

## Declarations and bounded strings

get_cpu_device is actually declared by ACK include/linux/cpu.h:39. The patch
adds that direct include. The four missing-prototype symbols are only defined
and referenced in msm_common.c across the full C/header source inventory, and
none is exported. Their definitions become static; no public ABI is invented.

The backend parser scans at most 20characters into a zero-initialized 21-byte
array, then copies to a 21-byte allocation. Replacing removed strlcpy with the
actual strscpy API retains the resulting NUL-terminated string; neither old nor
new return value is used. ACK include/linux/string.h:92-114 documents those
copy/termination/error semantics. The new direct string header supplies the
real declaration. Allocation failure still returns a NULL output.

## Platform callback and formats

ACK platform_device.h:241 requires void (*remove)(struct platform_device *).
The exact machine remove callback now returns void and drops its sole constant
zero return. Its actual three cleanup calls retain their order. The two failing
format calls now account for both existing strings and use %zu for size_t len.
They do not change probe control flow or NVMEM validation.

## Verification

The ignored local `work/audio-asoc-runtime-api/verify.py` passed eight isolated checks. It compiles five actual complete changed
functions, the exact ACK codec accessor/iteration macros, and the actual ACK
remove member declaration under explicitly limited host-only field, allocation,
logging, channel-map and cleanup scaffolding. Cases cover runtime ID versus a
different DAI-link ID, once-only crash cleanup, bounded 20-character backend
names/allocation failure, one/three/eight/nine codec counts with two CPU DAIs,
unchanged WCN channel-map errors, and the void callback cleanup calls.
Separate checks verify exact source evidence, private linkage scope, strict
patch application and both complete changed-file byte hashes.

The generated fixture is a host regression aid, not actual kernel structure
layout, scheduling, hardware I/O, power management, HDI or HarmonyOS7 execution.
Full kernel compilation and physical Tapas validation remain required.

## DSP, IPC and LPASS source layer

Active patch 0003 is a separate four-file source layer. Its shared GPR header
retains const through actual ACK `container_of_const`; bus `.match` and
`.uevent` callbacks use the exact target signatures. The two exported state
setters receive shared prototypes, while notifier helpers become private after
a complete source call-site audit. Packet and state operations are retained.

ADSP removal uses the target void callback and preserves cleanup order and
NULL paths. Both firmware-name copies use `strscpy` with the existing actual
`strlen + 1` allocation, now represented as `size_t`. LPASS includes the public
GPIO driver/pinctrl definitions, uses the target `PIN_CONFIG_LEVEL`, and
propagates the actual pin configuration result through the integer GPIO `.set`
callback. Its removal/PM declaration changes retain existing operations.
The matching LPASS implementation in the pinned ACK independently demonstrates
these pin-config/GPIO API changes. No replacement IOMMU or SCM result is added.

The complete 418-file input snapshot matched the real failed audio run's
source inventory. Strict isolated application verified all 418 outputs with
414 unchanged. Five limited host cases compiled actual GPR header/functions,
remove paths, LPASS callbacks and ADSP copy/allocation blocks. They are source
and fixture checks, with no actual kernel/peripheral execution.

`patches/audio/core-api-review.json` and `asoc-api-review.json` retain exact
primary source URLs, hashes and review scope. `active-series.json` records
the selected patch bytes and full changed-file readbacks. The original
per-layer review records are preparation snapshots, not later build claims.
PDR's distinct service lookup is now selected as a separate common-provider
[extension](pdr-provider-port.md), applied to both GKI and SoC before their
builds. It preserves named-service semantics; actual new kernel/module builds
and consumer CRC closure are still pending.


## State input and SoundWire source layers

Selected patch 0005 changes only `asoc/msm_common.c` atop patch 0004. A bounded
local copy must contain two complete base-10 unsigned tokens, a separating
kernel whitespace character, an ID strictly below the allocated entry count
and state 0 or 1. Negative, incomplete, overflowing, embedded-NUL or trailing
junk input returns `-EINVAL` before state/session mutation. Optional plus,
zero padding and outer kernel whitespace remain accepted. The original
10-byte input limit and successful `count` return remain unchanged. A storage
and ID check precedes the runtime's first indexed log/access. Ten host cases
use the actual callbacks, ACK parser/string functions and kernel ctype table
under explicit external-call/type fixtures, including both PCIe branches.
These are bounded source tests, not a lifetime or hardware proof.

Selected patch 0006 changes only `soc/soundwire.c`. It uses ACK's actual
`of_alias_from_compatible()` and retains the caller's `< 0` check; the old and
new helpers accept empty/truncated copies with zero return. `strscpy()` keeps
the bounded name copy and ignored return. The public `bus_get_kset()` replaces
private bus state observation; its result is borrowed, neither dereferenced
nor put, and supplies no held registration reference or teardown guarantee.
The bus match callback retains const through `container_of_const`; the distinct
`device_driver.remove` callback correctly stays `int` in this ACK. Eight host
cases exercise actual functions/header contracts, copy/alias edge cases,
registration failures and expected const/callback compilation failures.

The two preparation snapshots are `patches/audio/state-bounds-review.json`
and `soundwire-api-review.json`. Complete combined application reread all 419
files after the four OEM exclusions and six selected patches. The active
manifest pins all thirteen affected final files, including the prior added
IIR header. Full audio translation units, global modpost, physical Tapas,
firmware/codec routing and HarmonyOS 7 audio/HDI remain unverified.
