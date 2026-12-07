# Bring-up milestones and current blockers

## Current state

The expanded four-patch token/Binder/HDF candidate passed its complete
first-stage Linux 6.18.32 build in run `47777240874`, at
`41142594abbefaba3aa2e9a47c0549849b0a3213`. All 77 HDF C units and the full
kernel linked; all 1,046 retained artifact checksums passed. The structured
[compile record](../provenance/native-kernel-47777240874.json) identifies the
exact Image, config and stack. Earlier failures and source corrections remain
recorded in [build evidence](build-failures.md).

After fixing a guest Binderfs initialization assumption, VM run `47784977543`
passed the real token/cache, donor/legacy Binder reply-layout and minimal HDF
manager/listener/error tests against that unchanged kernel. Both guest children
exited zero and the actual retained console passed independent protocol
re-evaluation. The [runtime record](../provenance/native-vm-47784977543.json)
is explicitly scoped to disposable ARM64 QEMU with no SELinux policy. It does
not establish cross-process Binder identity, queued-event/PM completion, HDF
concurrency, donor execution or physical Tapas drivers. Reviewed queue,
delivery-receipt, client-origin and kevent changes are now selected as patches
0005–0008. This expanded candidate needs a fresh kernel/runtime cycle; see
[HDF event integration](hdf-event-integration.md).

Corrected Android full-baseline run `47759755122` passes media and vendor
compilation but fails its final audit with 95 uncovered stock module entries;
see [vendor recovery](vendor-build-recovery.md). A later vendor run compiled
the scoped GPIO-vibrator module, but that does not retroactively change the
full run's missing-entry count. The current audio source path has corrected
configuration parsing and exact OEM-link export; a fresh compiler attempt is
in progress. Native SoC/peripheral rebuilding and explicit same-build module
provider/CRC closure remain required, separately from file-name coverage.
The [parent-token investigation](parent-token-registry.md) identifies a separate
setter wire contract while leaving allocation, authorization and lifetime
semantics unresolved.
The selected HarmonyOS 7 BASE
package and all seven extracted images passed their complete SHA-256 checks.
[Static donor analysis](donor-abi.md) and [IPC analysis](donor-ipc-abi.md)
corroborate token and Binder wire values and identify HDF, memory, storage and
auxiliary-mount requirements. Matching-model auxiliary images are acquired;
their independent versions and pairing limits are recorded in
[auxiliary evidence](donor-auxiliary.md). No Tapas
boot or hardware-driver tests have been established.
The [public Tapas OTA reference](tapas-boot-reference.md) now establishes its
v4 split boot-container layout, static DT identities and Android ramdisk mount
declarations. It does not establish the user's GPT or runtime board selection;
six of its eight selected images differ from the upstream stock pins.

## Required engineering sequence

1. Reproduce the pinned Android kernel baseline on a compatible Linux builder.
   Retain Image/config/Module.symvers hashes, module coverage, DT binding audit
   and full build logs. Resolve upstream profile/README contradictions with logs.
2. Obtain a legally accessible complete HarmonyOS 7 donor package, exact build,
   package SHA-256, official version evidence and reproducible extraction log.
   Inspect its actual partitions, init/services, ELF loaders and dependencies.
   Do not use the HarmonyOS 5 donor with a version label change.
3. Audit stock Tapas boot/vendor_boot headers, DTB/DTBO and partition geometry.
   Verify actual board IDs against the profile. Collect bootloader state and
   firmware baseline before designing a temporary boot experiment.
4. Implement reviewed 6.18 kernel ABI changes against the actual HMOS7 donor:
   Binder/IPC token layout, access-token device, HDF, security ABI and memory
   behavior. Add focused tests. Keep enforcement semantics; never fake success.
5. Implement Tapas BSP/HDI services: display/buffer/GPU, input, storage/power,
   WLAN/BT, audio, sensors, cameras and radio. Match musl/bionic dependencies,
   firmware interfaces and Qualcomm daemon contracts. Keep userspace BSP as a
   distinct component rather than pretending it is supplied by Linux drivers.
6. Assemble images only after matched ABI tests and verified geometry. Keep
   measured runtime evidence for each matrix row; add stock recovery procedure
   before any separately authorized device boot/flash testing.

## Inputs not supplied yet

- Donor signature/authenticity assessment, complete ABI inspection and
  redistributability review. BASE and auxiliary acquisition is complete;
  OEM auxiliary pairing and Tapas storage adaptation remain unverified.
- Actual stock images/geometry and boot logs from the user's Tapas unit.
  The public OTA reference supplies source material, not those device observations.
- Complete native vendor coverage, selected-provider ABI closure and runtime
  evidence beyond the scoped token/Binder/HDF QEMU tests. The local ARM Termux
  host stores and inspects sources/data; hosted x86-64 Linux runs the kernel build.

These are evidence/environment dependencies, not a request to repeat the
original requirements. Until they are resolved the requested complete HarmonyOS
system cannot be delivered or advertised as buildable and fully working.
