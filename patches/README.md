# Kernel adaptation stacks

The Android baseline patches remain in the pinned kernel/sm6225 dependency.
`linux-6.18/series.json` now selects genuine common NEXT access-token and Binder
interfaces. Patch checksums and the ACK base are verified before application.
See its PROVENANCE.md for security semantics, input hashes and test limits.

This stack is an implementation candidate; it does not yet establish commercial
HarmonyOS 7 ABI compatibility or a working Tapas system. No fs-verity/code-sign
success stubs or forced-permissive device policies are included.
