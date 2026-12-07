# PDR named-service provider source extension

`manifest.json` selects the corrected frozen ACK and SoC patches. Their exact
source identities and complete two-file pre/post hashes are mandatory. The
SoC preimage already includes the pinned reconstruction's two timer API edits.
`preimages/` contains the four small public upstream GPL source/header snapshots
for offline host tests; these are test data and are not copied into build overlays.

The preparation review snapshot records thirteen bounded host checks of eight
actual complete provider functions per variant. It is historical source-contract
evidence with explicit fixtures and limitations, not a kernel/module build.
The corrected restart check reads lookup kind only after locked membership
validation. The extension retains distinct ordinary-domain and named-service
subscriptions, bounded domain/service joining, and honest disabled-API errors.

`tools/pdr_build.py` applies only the two allowed real text changes using private
temporary Git metadata and a complete readback, never parent-repository discovery.
It accepts only exact pinned preimages or an exact existing source receipt plus
postimages. Unknown/mixed source, missing fields, foreign receipt, symlink or
unrecognized already-patched data fails closed. A recognized receipt left after
a source reset does not substitute for applying and rereading both files again.
Receipt creation is exclusive. An I/O failure may leave incomplete source or a
partial receipt; no successful receipt is inferred and a fresh reset is required.

Source receipts do not inspect Git HEAD or authenticate a whole checkout. They
record local two-file consistency only, with all compile/CRC/runtime flags false.
The actual overlay source application is separate from native HDF application;
see `docs/pdr-provider-port.md` for build and VM admission boundaries.

Unresolved inherited problems include release/UAF and callback requeue before
producer quiescence, nonprogressing locator pagination/stale optional fields,
duplicate notifier lookups, endpoint and queued-ACK races, opaque-pointer ABA,
and audio client registration/error/lifetime handling. Quiescent host release
checks are not concurrent teardown proof. No fake success or timeout-policy
change is part of these patches.
