# Bring-up milestones and current blockers

## Current state

Corrected hosted full-baseline and native-candidate kernel attempts are running
from commit `46d23a6262774554636c47b1d941d7ca44941045` (runs `47667020276`
and `47667025139`). The first attempts failed in host libclang selection and
native patch application; [the retained evidence](build-failures.md) records
both failures and their tested source corrections. A checksum-pinned common
NEXT access-token/Binder implementation candidate exists; full compilation and
commercial-7 ABI validation remain pending. The selected HarmonyOS 7 BASE
package and all seven extracted images passed their complete SHA-256 checks.
[Static donor analysis](donor-abi.md) corroborates two legacy token wire values
and identifies HDF, memory, storage and auxiliary-mount requirements. No Tapas
boot or hardware-driver tests have been established.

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
  redistributability review. BASE acquisition is complete; matched auxiliary
  version/preload images and Tapas storage adaptation are being investigated.
- Actual stock images/geometry and boot logs from the user's Tapas unit.
- Successful results from the newly launched hosted Linux x86-64 build; the local
  ARM Termux host stores and inspects sources/donor data.

These are evidence/environment dependencies, not a request to repeat the
original requirements. Until they are resolved the requested complete port
cannot be delivered or honestly advertised as buildable/fully working.
