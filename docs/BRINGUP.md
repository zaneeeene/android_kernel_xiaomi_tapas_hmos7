# Bring-up milestones and current blockers

## Current state

The two-patch native-candidate first-stage build passed in run `47667025139`
at commit `46d23a6262774554636c47b1d941d7ca44941045`. The separate full
baseline run `47667020276` passed media, then failed vendor-module expansion.
Those results do not compile or validate the newly added HDF and donor-wire
patches. Expanded native run `47758525055`, at commit `18ebf86`, reached HDF
compilation and failed on missing function declarations. The source now has
the declaration/linkage corrections and an early HDF Kbuild check. The next
run `47763735455` exposed a nonkernel-only constructor helper in the Linux
branch; its conditional is now corrected. Run `47767712330` then stopped
before bootstrap because a negative host test expected Clang's warning
spelling instead of GCC's. That assertion is repaired without changing the
kernel patch. A successful expanded kernel build is still required.
Failures and their source corrections are
recorded in [build evidence](build-failures.md).
The vendor failure has a source-backed charger config correction in the
generated overlay. Corrected full-baseline run `47759755122` passes media and
vendor compilation but fails the final audit with 95 uncovered stock module
entries; see [vendor recovery](vendor-build-recovery.md). HDF reply
context/padding repairs and actual-ioctl VM tests are now included, but host
regressions do not establish that the compiled kernel passes those VM tests.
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
- A successful expanded HDF/IPC stack build, full vendor coverage and native
  runtime results. The local ARM Termux host stores and inspects sources/data.

These are evidence/environment dependencies, not a request to repeat the
original requirements. Until they are resolved the requested complete port
cannot be delivered or honestly advertised as buildable/fully working.
