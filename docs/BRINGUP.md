# Bring-up milestones and current blockers

## Current state

The recorded no-PDR eight-patch token/Binder/HDF checkpoint passed its complete first-stage
Linux 6.18.32 build in run `47799487292`, at
`673f512936852ed950fc1476c06d1edd20ff052e`. All 77 HDF C units and the full
kernel linked; all 1,046 retained artifact checksums passed. The structured
[compile record](../provenance/native-kernel-47799487292.json) identifies the
exact Image, config and stack. Earlier failures and the original four-patch
checkpoint remain recorded in [build evidence](build-failures.md) and
`provenance/native-kernel-47777240874.json`.

VM run `47804503664`, harness `b3f46df`, passed both real token/Binder/minimal
HDF tests and a separate real queued-event PM freezer cycle against the same
unchanged eight-patch kernel. Both actual retained consoles were independently
re-evaluated after exact bundle and hash verification. The PM child consumed
a real suspend event, checked resize/retry, sent one valid same-open ACK,
received async resume, and restored `pm_test`. The
[runtime record](../provenance/native-vm-47804503664.json) is scoped to those
disposable ARM64 QEMU operations with no SELinux policy. It establishes no
physical device/platform suspend, timeout veto, concurrency, cross-process
Binder identity, donor execution or Tapas drivers. See
[HDF event integration](hdf-event-integration.md) and [PM test](hdf-pm-test.md).

The current native selection retains those eight patch bodies and separately
requires the [PDR provider source extension](pdr-provider-port.md) in both GKI
and SoC. Its new stack identity is
`91e9677376271c97b1f8f0ef6dc3b4ddd0437bc42812480dfe7d2eca9671d623`.
No build or runtime result has yet been credited to that identity. The older
checkpoint remains immutable and cannot satisfy current artifact admission.

Corrected Android full-baseline run `47759755122` passes media and vendor
compilation but fails its final audit with 95 uncovered stock module entries;
see [vendor recovery](vendor-build-recovery.md). A later vendor run compiled
the scoped GPIO-vibrator module, but that does not retroactively change the
full run's missing-entry count. Audio run `47783780352` reached real C
compilation and failed
on Linux 6.18 APIs. Six reviewed mixer/core/ASoC/state-bounds/SoundWire patches are now selected.
Both PDR provider source extensions are integrated at their real build reset
boundaries; audio requires their current receipts and matching built export
metadata. Fresh native kernel/vendor/audio compilation remains pending; source
checks do not establish driver operation.
Native SoC/peripheral rebuilding and explicit same-build module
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
