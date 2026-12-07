# Parent HAP token registry investigation

Research date: 2026-12-07. Status: **partial; no registry implementation is justified yet**.
This is source research and read-only static analysis of the commercial Mate 60
HarmonyOS 7 donor identified in `donor-ipc-abi.md`. No proprietary program was
executed, image mounted, or phone accessed. No kernel patch or success stub was
added by this investigation.

## Result

The missing association is not part of the legacy permission bitmap. There is a
separate, source-confirmed parent-context setter at command **26**:
`_IOW('A', 0x1a, uint64_t)` = **`0x4008411a`**. Its observed public userspace
input is a full parent token with the CLI-invoker flag (bit 36) added. The getter
at command **9**, **`0x80104109`**, instead takes a binary token ID in a 16-byte
query and returns a full parent token. These are different input types.

The setter wire contract is a useful new lead, not a recovered implementation of
the donor kernel's registry. The currently pinned official OpenHarmony Linux
6.6 implementation still exposes only commands 1–8. The selected donor launch
paths use `SetSelfTokenID` and do not establish how a binary token is allocated,
how command 26 would bind it, or how a binding is removed. Returning a PID's
token, clearing a flag in the binary token, treating bitmap registration as a
parent registration, or making command 26 succeed without creating the required
state would invent security semantics.

## Pinned primary sources

The local source copies, API/ref receipts and SHA-256 manifests are ignored
research artifacts under `work/parent-token/`. They are not donor firmware
substitutes or evidence of a running port.

| Repository and pinned commit | Relevant files and observations |
|---|---|
| `openharmony/security_access_token` `17d88bfb36bea6c9370ba919ac41a22d16dd66b3` | `interfaces/innerkits/token_setproc/src/token_setproc.c` defines the command-9 query; `perm_setproc_c.cpp` defines the 260-byte permission registration; `frameworks/common/src/tokenid_attributes.cpp` identifies binary tokens; `services/accesstokenmanager/main/cpp/src/permission/accesstoken_info_manager.cpp` consumes the parent query. |
| `openharmony/kernel_linux_6.6` **`7446266c5403d259772d4ffc69be577f039990c2`** | Official GitCode master, observed 2026-12-07, commit date 2026-11-30. `drivers/accesstokenid/access_tokenid.c` and `.h` retain the eight-command permission implementation and no parent registry. Both files were fetched again by the exact commit. |
| `openharmony/accesscontrol_sandbox_manager` `78f23ee7782f4284191ab47f84ecc89301d3614b` | `modules/claw_sandbox/include/sandbox_device_ioctl.h:194–202` defines the setter. `modules/claw_sandbox/src/sandbox_manager.cpp:1109–1147` supplies the flagged parent token after setting the current task token, under `CONFIG_SHELL_SANDBOX`. |
| `openharmony/ability_ability_runtime` `a0047a48162ef9b18dd403c14925058d506c3d0f` | `cli_tool_framework/services/climgr/src/process_manager.cpp:48,268–305` defines the same setter and issues it in the forked child before executing the sandbox. |
| `openharmony/third_party_musl` `f8b797ff31c64673cbfa22817f6c5dd9760344a2` | Official GitCode commit observed 2026-12-07. `src/unistd/userid.c:29–64` enumerates GET_HAP_PTOKENID=9, SET_HAP_PTOKENID=26 and subsequent binary-permission commands. This enum names operations; it does not implement a registry. |
| `openharmony/startup_appspawn` `9677b17845b85fef798ee7efbb80d30c24cc654f` | Exact-commit file fetched from official GitCode: `modules/common/appspawn_custom_config.cpp:142–177` independently enumerates command 26. Its enumeration alone does not establish a call site. |

Official current-kernel source URLs:

- <https://raw.gitcode.com/openharmony/kernel_linux_6.6/raw/7446266c5403d259772d4ffc69be577f039990c2/drivers/accesstokenid/access_tokenid.c>
- <https://raw.gitcode.com/openharmony/kernel_linux_6.6/raw/7446266c5403d259772d4ffc69be577f039990c2/drivers/accesstokenid/access_tokenid.h>

The C file is 10,613 bytes, SHA-256
`aff9ef52dcad4a2f9cbcdd4b5c3164e6766578e0557d9fe0074ac7c8810717d2`.
The header is 1,935 bytes, SHA-256
`a8e0461a71f3791a809c6a597aa9eddaa74527fe4abd2d0517af24c3c4760f1a`.
The official GitCode commit API, branch API and `git ls-remote` agreed on that
commit. The older Gitee master is separately pinned at
`92eab4515c2c112e5d91e67bd50be5aec2c35622` (2025-09-05); its 10,253-byte C
file is not the current GitCode master. Do not assign the current hash to the
older cached file. GitHub's official 6.6 repository was empty when queried.

## Getter, token type and error semantics

`token_setproc.c:40–75` defines `uint32_t bin` at offset 0 and `uint64_t parent`
at offset 8. The wrapper rejects a zero binary ID or null output pointer, opens
`/dev/access_token_id`, sends the query, returns saved `errno` on failure and
copies the returned parent only on success. These source observations agree
with the actual donor command and stores/loads already documented in
`donor-ipc-abi.md`.

`access_token_basic_type.h:33–50` gives `type_ext` a distinct bitfield;
`TokenIDAttributes::IsBinTokenId` tests `type_ext == 1`. The mock-test helper in
`token_info_manager_bin_mock_test.cpp:69–75` sets that field only to construct a
test input. It then mocks the parent lookup. It is **not** an inverse mapping
algorithm or proof that clearing `type_ext` produces the parent.

`AccessTokenInfoManager::ResolveQueryTokenID`, lines 1047–1072, has explicit
failure handling:

- A non-binary token is used directly, without command 9.
- `GetParentHapTokenID` returning `ENOTSUP` produces `ERR_IOCTL_UNSUPPORT`.
- Other query errors or a zero parent produce `ERR_TOKENID_NOT_EXIST`.
- On success, it interprets the returned 64 bits as `AccessTokenIDEx` and queries
  HAP information using its low 32-bit token ID.

`GetHapTokenInfo` maps a failed resolution to `ERR_TOKENID_NOT_EXIST`. This is
public-source behavior, not a claim that the donor executes exactly that
revision or that deliberately missing the feature permits a complete boot.

## What registration actually carries

Pinned `perm_setproc_c.cpp:34–44,56–86` constructs:

```c
struct IoctlAddPermData {
    uint32_t token;
    uint32_t perm[64];
};
```

The donor's `/system/lib64/platformsdk/libpermsetproc_shared.z.so` is 18,992
bytes, SHA-256
`051ad2db1a5fe3ac0c3e518b390de02259c9096b13c6ca38988f1f602be50d23`.
LLVM static disassembly and XZ-decoded mini-debug symbols independently show:

| Function and VA | Direct evidence |
|---|---|
| C++ `AddPermissionToKernel` `0x34dc` | Builds the bitmap; puts the 32-bit token at buffer offset 0 at `0x3580`; fills 256 bytes starting at offset 4; issues **`0x41044105`** at `0x3618`. |
| C `AddPermissionToKernel` `0x4210` | Validates/copies up to 256 bitmap bytes; writes token at `0x4268`; issues the same command at `0x4304`. |
| C/C++ `RemovePermissionFromKernel` `0x3688` | Stores one 32-bit token and issues **`0x40044106`** at `0x36ec`. |

The actual donor manager links to this library. `AddHapTokenInfo` calls
`PermissionKernelUtils::AddHapPermToKernel` at `0x4d6f4`, which calls the imported
C++ add wrapper at `0x5c1fc`. `RemoveHapTokenInfo` calls its permission-removal
wrapper at `0x4dbc8`, whose imported remove call is at `0x5c294`.
These observations establish real permission registration/deletion; they expose
no parent field or binary-to-parent registry update.

In pinned current Linux source, `add_node_to_tree` replaces an existing token's
permission payload or inserts a token-keyed node. `remove_node_by_token` removes
that same node. The tree's `parent_node` variable is a tree-structure pointer,
not a HAP-parent token. The source contains no parent-HAP association field.

## The separate parent-context setter

The sandbox source takes `tokenId`, calls
`TokenIdKit::AddCliBinaryInvokerTokenFlag`, and passes the address of the resulting
64-bit value to command 26. The bit-36 flag is independently visible in the
actual donor `libtokenid_sdk.z.so`, as recorded in `donor-ipc-abi.md`.

Its `SetAccessToken` first calls `SetSelfTokenID(callerId)`, then only for a shell
sandbox with `CONFIG_SHELL_SANDBOX` calls the parent setter. The CLI manager
source instead installs the flagged parent context in its forked child before
executing the sandbox. Therefore the setter associates context with the current
execution path; these callers supply neither an explicit binary ID, PID nor
registry operation code.

That last point is a source-level observation of the request contents, not a
proof of whether the kernel immediately allocates a new binary token, delays
allocation until exec, or stores a context that some other operation uses.
Those alternatives have different inheritance and cleanup requirements.

## Donor boundary and ruled-out library

Selected additional donor files were extracted read-only with `dump.erofs
--cat`; extraction records and hashes are in `producer-extraction.json` under
the ignored research directory.

- `libappspawn_common.z.so`: 161,840 bytes, SHA-256
  `dee7aa724aa0e0b3caa19ea107a2318fc4c181790447df80b9f29d09e1c03272`.
  Exported `SetAppAccessToken` starts at `0xf8c4` and calls `SetSelfTokenID` at
  `0xfae4`. Its inspected success path logs and returns.
- `/system/bin/claw_sandbox`: 171,096 bytes, SHA-256
  `734393b9dcbc152967bb18e603c348a9920168b3eb4e7152e09e5b6cc2f639f9`.
  Its token-selection path at `0x15320` selects the caller token for the
  `shell` case or configured token otherwise, calls `SetSelfTokenID` at
  `0x153a8`, then returns on success. It does not contain the newer source's
  command-26 operation in this inspected path.

No command-26 producer was established in those inspected donor paths. This is
not an exhaustive absence claim for every donor binary or indirect call.

`/system/lib64/platformsdk/libsec_shared.z.so` is a symlink to
`../chipset-sdk-sp/libsec_shared.z.so`. The regular ELF is 63,048 bytes,
SHA-256 `8b1f76e78c8a3793b660c6a6f0abb88293b9fae8b3e23132c71c9933ff75e3ed`.
REA's complete dynamic-export inventory identifies 51 SecureC memory/string,
formatting and scanner exports, including `GetHwSecureCVersion`; it exposes no
token registration API. Evidence:
`ev_e22a92a34aea679b1001d8f90d2bfbf8a9f954a5fa003d8a4142ed59203ba756`,
exported to `work/parent-token/rea-evidence.json`. This only covers exported
symbols, not every hidden implementation or runtime action.

REA's separate objdump attempt was refused before launch because Android host
process-ownership admission reported `baseline_unavailable`. The successful
LLVM disassembly above is ordinary shell-tool evidence, not a fabricated REA
result. No engine or platform setting was changed to bypass that refusal.

## Required evidence before a real implementation

The query and setter selectors/layouts are known. The following registry
semantics remain unresolved and must not be filled with successful no-ops:

1. Which kernel operation allocates a binary token and commits its full parent
   association; whether command 26 itself does this or supplies later context.
2. Who may set/replace/clear parent context, including validation of token type,
   caller identity, CLI flag and cross-namespace behavior.
3. The key's generation/reuse policy; lookup result for a missing, stale or
   non-binary token; synchronization with token queries.
4. Whether bindings follow credentials, tasks, thread groups or executed images;
   behavior across fork, clone, exec, credential changes and process exit.
5. Deletion/reference-count behavior and its relationship, if any, to SPM token
   references or HAP permission removal.

The next bounded probe is the actual donor CLI-process producer and the kernel
implementation behind command 26 and command 9. Prefer a pinned official vendor
kernel release or static donor-kernel function evidence. The newly discovered
public callers provide exact names/selectors to locate that path. If it remains
unavailable, keep the feature explicitly unsupported and keep this gap open;
do not turn a user-space wrapper contract into a claim of a working registry.
