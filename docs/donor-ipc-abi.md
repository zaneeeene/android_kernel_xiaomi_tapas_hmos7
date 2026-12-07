# Donor Binder and access-token ABI observations

## Identity and boundary

Read-only static inspection of actual Mate 60 `BRA-AL00` HarmonyOS 7 donor
`BRA-LGRP1-CHN 207.0.0.111(SP10)` on 2026-12-06. Package SHA-256:
`cc9602470e03cfae71302ff2c785c62fa63a0cc6e69ab5d323003f85288bfc69`.
See `donor-abi.md` for verified package/image provenance and signature limits.
Selected regular files were extracted with the source-built `dump.erofs --cat`;
no proprietary file was executed, image mounted, or phone accessed.

All observations are static. Boot, hardware, full kernel ABI and runtime
verification remain false. A C/UAPI compile or legacy guest test does not
validate these new donor payloads. The 32/40-byte payload mismatch below is an
actual contradiction of the legacy-only patches, not a claim of working
compatibility after changing a constant.

Ignored raw files and extraction hashes are in `work/donor-ipc-abi/files/` and
`work/donor-ipc-abi/extraction.json`. Headers, dynamic symbols, XZ-decoded
`.gnu_debugdata` symbol tables, strings and LLVM AArch64 disassembly are in
`work/donor-ipc-abi/evidence/`, named `<library>.<kind>.txt`. Local symbols come
from mini-debug data; disassembly labels can show the nearest exported function
instead. Explicit VAs below refer to the original ELF before load bias.

## Confirmed Binder payload contradiction

System `/system/lib64/platformsdk/libipc_core.z.so` is a symlink containing
`./libipc_single.z.so`, not a distinct implementation. Actual `libipc_single.z.so`
(566600 bytes) SHA-256:
`4bd7f125f4fa851f62020752f2339bd6573d96e755863235e07b01354d6da20a`.

Actual donor calls differ from `patches/linux-6.18/0001-ohos-access-token-binder-6.18.patch`:

| Operation | Donor wire value | Donor payload bytes | Existing patch value / bytes |
|---|---|---:|---|
| Feature set | `0xc008621e` | 8 | `0xc008621e` / 8 |
| Access tokens | **`0xc020621f`** | **32** | `0xc010621f` / 16 |
| Sender info | **`0xc0286220`** | **40** | `0xc0186220` / 24 |

`BinderInvoker::GetAccessToken` at `0x7bc50` constructs `0xc020621f`
(`0x7bc7c`, `0x7bc90`), zeroes a 32-byte request and calls
`BinderConnector::WriteBinder` at `0x7bc98`. It consumes only two returned
64-bit fields at offsets **0 and 8** (`0x7bc9c`), zeroing outputs on failure.
It does not load the returned 16 bytes at offsets 16–31 in this function.

`BinderInvoker::GetSenderInfo` at `0x7bce8` constructs `0xc0286220`
(`0x7bd14`, `0x7bd28`), zeroes 40 bytes and calls the same transport at
`0x7bd38`. It consumes the first two 64-bit fields and a **32-bit PID at
byte offset 32** (`0x7bd3c`, `0x7bd44`), zeroing all three outputs on failure.
The original patch's old PID location at byte offset 16 is therefore wrong
for this command. The observations do not establish the width or meaning of unused
bytes 36–39, nor do zero-initialized requests establish reserved output fields.

The transaction receive path inlines the same larger commands at `0x7c6b0`
and `0x7c6e4`. It reads the first 16 bytes and sender PID at offset 32, and
stores zero identity on ioctl failure (`0x7c6b4`–`0x7c714`). There is no retry
using the legacy 16/24-byte requests in these inspected failure paths.

**Resolved with pinned primary source:** bytes 16–31 are `__u64 reserved[2]`
in official `openharmony/communication_ipc` commit
`bbb92dbb2f52aca54ab268307c9476ac1802f3ff`, `sys_binder.h` lines 168–177.
The actual local source is retained under `work/hmos7-source/sys_binder.h`.
It defines exactly two token IDs, those two reserved slots, and then a 64-bit
`sender_pid_nr` in the 40-byte sender form. The receiver's 32-bit load is
therefore a narrowing userspace read, not proof of a 32-bit kernel PID field.
Zero reserved output is justified by this source; duplicated tokens or invented
four-token state are not. Legacy command selectors must remain distinct because
ioctl size/direction bits are part of the selector.

## Feature negotiation and transaction identity

`libipc_common.z.so`, system `/system/lib64/platformsdk/`, 67312 bytes,
SHA-256 `a6d459a80cd082c8805fe558f3b5f0feb772e242d6c049fc7810b6af492b63e0`,
contains `BinderConnector`. `OpenDriver` first checks Binder protocol version
8 (`0xf368`–`0xf378`), then invokes `0xc008621e` with an eight-byte buffer at
`0xf390`. Returned feature bits are cached at object offset `0x30`
(`0xf3ec`–`0xf3f4`). A failed query zeroes the mask at `0xf54c`.

Actual feature predicates are:

- bit 0: access tokens, `IsAccessTokenSupported` at `0xf768`;
- bit 2: real sender PID, `IsRealPidSupported` at `0xf780`;
- bit 3: refresh recipients, `IsRefreshSupported` at `0xf78c`.

Patches 0001/0002 alone advertise bits 0/2 but only implement the old
token/sender commands. The donor's receiver selects the larger sender ioctl when bit 2 is
set; otherwise it selects the larger token ioctl when bit 0 is set
(`0x7c680`–`0x7c6e4`). Thus successful feature negotiation with the existing
mask does not avoid the payload contradiction. No bit for an additional token
UID feature was independently decoded from these three predicates.

`WriteBinder` forwards the requested command and pointer unchanged to libc
`ioctl` (`0xf804`–`0xf810`), returns negative errno on failure and retries
`EINTR`. It does not translate a larger request to the legacy kernel ABI.

`BinderInvoker::OnTransaction` at `0x7cc2c` reads either the standard 64-byte
transaction body or the 72-byte security-context form, selecting 72 for
`0x80487202` (`0x7cc58`–`0x7cc88`). Security context is the pointer at transaction
offset 64 (`0x7cca4`, `0x7c644`), copied into caller SID state as a C string;
null maps to an empty string. The ordinary transaction provides sender PID at
24 and sender EUID at 28 (`0x7c668`–`0x7c678`). The extension can replace the
separate real-PID field with the PID from offset 32 of its sender reply.
Security hooks must remain real; a fixed SID or invented token is not justified.
Whether the real PID is global or namespace-relative cannot be learned from a
userspace integer load and remains unverified. The one-way behavior of patch
0002 also remains unverified by this static receiver analysis.

## Legacy task tokens and parent-token lookup

Actual `/system/lib64/platformsdk/libtokensetproc_shared.z.so`, 21984 bytes,
SHA-256 `4867e8d2c10b794df710377e1f85ebd9675b054db2ed23d79847f51da0ff307a`,
contains these mini-debug named implementations:

| Function entry | Ioctl / call VA | Observed payload |
|---|---|---|
| `GetSelfTokenID.cfi` `0x532c` | `0x80084101` / `0x5390` | 8-byte output |
| `SetSelfTokenID.cfi` `0x53f0` | `0x40084102` / `0x5454` | 8-byte input |
| `GetFirstCallerTokenID.cfi` `0x54ac` | `0x80084103` / `0x5510` | 8-byte output |
| `SetFirstCallerTokenID.cfi` `0x5570` | `0x40084104` / `0x55d4` | 8-byte input |
| `GetParentHapTokenID.cfi` `0x5230` | **`0x80104109`** / `0x52e0` | 16-byte in/out descriptor |

For command 9, the first argument is stored as 32 bits at descriptor offset 0
(`0x52dc`) and the result is loaded as 64 bits at offset 8 (`0x52ec`,
`0x52f8`), after zero-initializing all 16 bytes. The donor manager independently
uses the same selector at `0x4fb84` in
`AccessTokenInfoManager::GetHapTokenInfo` (`0x4fa64`), after checking whether
the requested token is a binary token. It places that **token ID**, not a PID,
at offset 0 and uses the returned parent HAP token to query HAP information.
This is not evidence for resolving a token from a task PID or returning the
input token unchanged. Token ioctl cases 1–8 do not provide this parent-token registry operation.
The pinned official `openharmony/security_access_token` commit
`17d88bfb36bea6c9370ba919ac41a22d16dd66b3`, `token_setproc.c` lines 40–43,
independently names its descriptor fields `uint32_t bin` and `uint64_t parent`;
local source is `work/hmos7-source/token_setproc.c`. This source agrees with
the donor stores/loads. Patch 0004 deliberately does not implement a guessed
parent registry.

No additional self/first-caller token slot was established by these selected
wrappers. Their task APIs continue using eight-byte legacy tokens despite the
larger Binder query payloads. Kernel authorization cannot be inferred from
successful-looking userspace call code: these libraries were never run.

`libtokenid_sdk.z.so`, SHA-256
`d766ffc7c424f1e5453c375a18d22d2084c08378104f952326d03218e939ad26`,
contains `TokenIdKit::GetRenderTokenID` at `0x21fc`: for a nonzero low 32-bit
token it masks to 32 bits and sets bit 25 (`0x2214`–`0x2218`). Its system-app
check tests full-token bit 32 (`0x21e8`), and CLI-invoker helpers set/test bit
36 (`0x227c`, `0x22e8`). These support the render flag's numeric meaning;
they do not establish permission to set a token. Donor passwd identifies
`nwebspawn` as UID 3081, independently of any kernel authorization policy.

## Critical SPM unsupported negotiation

Actual `/system/lib64/libaccesstoken_manager_service.z.so`, 820408 bytes,
SHA-256 `f39a2d04891db3d004b54bc8189f1a00f603dfc5b0195f03df3a1cd28dd21776`,
has mini-debug function
`PermissionKernelUtils::IsKernelSupportSpm()` at **`0x5c3f4`**.

It opens `/dev/access_token_id` and issues exact **`0x80044119`** (type `'A'`,
number 25, read direction, four-byte argument), libc ioctl call **`0x5c4d8`**.
After ioctl failure it reads errno at `0x5c57c`–`0x5c580`. Its decision is
**`errno != 95`**, not `ioctl == 0`: comparison at `0x5c4fc`, `cset ne` at
`0x5c504`, then stores/caches the boolean at `0x5c51c`. Only
**`EOPNOTSUPP` (95)** marks this selector unsupported; `ENOTTY` (25) is
misclassified as supported by this actual donor path. On ioctl success it uses
zero as the status and therefore marks support true. The inspected decision
does not use the returned version value to determine this boolean.

Mini-debug resolves confirmed callers in the same ELF as
`AccessTokenManagerService::QueryStatusByPermission` (call `0x82cac`),
`AccessTokenManagerService::VerifyAccessToken` (call `0x899c8`) and
`AccessTokenManagerService::Initialize` (call `0x92444`). At `0x82cb4`, true
selects a kernel-permission read
through `GetPermissionsFromKernel` at `0x82d04`; false follows an alternate
permission iteration. This establishes a real permission-path difference,
without claiming a tested boot failure.

**Precise supported correction:** if SPM is not implemented, handle exact
query `0x80044119` with real `-EOPNOTSUPP`. This is an honest unsupported
response required by the observed feature negotiation, not a successful SPM
stub. Keep unknown/malformed other ioctl selectors rejected. Do not advertise
SPM, invent a version or return success for permission operations. Init's
separate fallback documented in `donor-abi.md` does not establish this daemon's
fallback; their control flow differs.

The same tokensetproc library contains SPM operations 16–25 with batch,
entry, UID-reference and token-reference requests. Their presence does not
supply those kernel semantics. In particular, a legacy permission bitmap
contains no independently observed parent HAP association. Add/registry data
must be recovered before implementing parent lookup or these reference APIs.


## Patch 0004 and bounded verification

`patches/linux-6.18/0004-hmos7-ipc-wire-and-feature-negotiation.patch` corrects
the inspected wire contradiction after patches 0001/0002; HDF patch 0003 is
disjoint. The correction uses canonical `struct access_token` (32 bytes),
`struct binder_sender_info` (40 bytes, 64-bit PID at 32), and separate named
legacy structures/selectors for 16/24 bytes. Both paths copy the real cached
sender/first-caller identity. Canonical reserved slots start at zero rather
than copying arbitrary bytes from thread state. Existing enqueue snapshots,
transaction delivery and Binder security hooks are unchanged by this patch.
Exact access-token query `0x80044119` returns `-EOPNOTSUPP`; no SPM operation
is made successful and no parent association is fabricated.

The patch SHA-256 is
`b84b392b0cf9bf0400c7dbe1bfd20bdc91d12ebc4f144e053ee5bc79784dfcb4`.
`patches/linux-6.18/ipc-wire-source-sha256.json` records source and donor byte
identities. Actual application checks used ten SHA-256 checked ACK 6.18.32
preimages, the pinned bootstrap's KernelSU append/substitution, and real
`git apply --check --whitespace=error-all` plus application of patches
0001/0002/0003/0004 in order. All passed, including a reverse check for 0004.
The ignored receipt is `work/donor-ipc-abi/stack-validation.json`.

`tests/native/uapi-layout-test.c` now checks canonical and legacy sizes,
offsets, reserved/PID widths, ioctl numbers and the SPM probe selector. It was
strictly compiled and executed as a small host layout program against the
resulting UAPI headers. This does not execute a donor or invoke kernel ioctls.
`tests/native/access-token-selftest.c` was strictly compiled, **not run** here.
Its new disposable-kernel checks poison canonical outputs, check zero identity
before any received transaction, check reserved zeros and legacy output
canaries, and verify exact SPM unsupported versus malformed-size rejection.
The existing VM runner's original PASS marker is retained.

Kernel `checkpatch.pl --no-tree --strict` reported zero errors, zero warnings
and zero checks for patch 0004. Full kernel compilation, executing the new
selftest in a newly patched VM, cross-process/nested/one-way identity tests,
all remaining token/SPM features and authorized Tapas runtime remain separate
unverified work. Source and host tests do not make the full port complete.
