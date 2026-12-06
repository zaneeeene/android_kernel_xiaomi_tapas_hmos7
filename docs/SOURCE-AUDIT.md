# Source audit — 2026-12-06

Exact reference commits are recorded in sources.lock.json.

## Product version

Huawei officially identifies HarmonyOS 7 at:
https://consumer.huawei.com/cn/harmonyos-7/
https://consumer.huawei.com/cn/support/content/zh-cn16103427/

The FAQ records a September 7, 2026 launch. It distinguishes Huawei's product
from the OpenHarmony source available to other manufacturers. A public Mate 60 HarmonyOS 7 full-package candidate has now been metadata-
inspected; see donor-research-2026-12-06.md. Full streaming acquisition and
package digest verification are in progress; signature authenticity is unproven.
OpenHarmony version numbers are not a mapping to Huawei product versions.

## Requested kernel

The dependency is a small integration/patch repository, not a full kernel
checkout. scripts/bootstrap-inputs.py reconstructs external sources. Its actual
ACK pin ff4a6c3bb0f471a9dd186293a47b62c83829b97d has Makefile version 6.18.32.
The README's 6.18.66 migration is not the selected bootstrap revision.

Upstream README claims Android hardware boot success, while the tracked
profiles/tapas-stock.json still says kernel_6_18_boot=not-attempted. Historical
coverage reports also differ. Preserve that conflict; no claim is promoted to
this project's hardware evidence. Media CI compilation is distinct from boot.

Upstream contains no Harmony adaptation in its tracked integration files at the
pin. Its x86-64 prebuilts and systemd-run wrapper do not run natively in Termux.
Upstream image packers have hardcoded /home/sanketrohilla paths and unresolved
partition-size assumptions. This project's wrapper deliberately does not expose
those packers. Packaging requires actual stock boot metadata and geometry.

## Reference ports

- sweet: HarmonyOS 5.1 Pura 70 donor + 4.14 kernel. Useful source organization,
  access-token/Binder ABI reference, build/sysroot and HDI designs.
- lemonadep: 5.4 patch port; docs/LEMONADEP.md says NOT COMPILED and remaining
  boot/init/vendor work is unfinished.
- dodge: HarmonyOS 5 on OnePlus 13, Android host/DSU-based integration. Its
  claimed UI milestone does not prove native HarmonyOS 7 Tapas support.
- UniOHOS: separate SoC kernels and userspace BSPs, with board-specific profiles.
  XRING/Kirin hardware and DIJUNIPC contracts cannot be copied onto SM6225.

Do not carry across Sweet's fake-success fs-verity/code-sign changes,
store-only memory-manager knobs, forced-permissive/reboot suppression or
Sweet panel/charging/NFC assumptions. Security behavior must be implemented and
version-matched; a success-returning stub is not a driver or an ABI port.

## Driver boundary

OpenHarmony reference interfaces:
https://github.com/openharmony/drivers_interface
https://github.com/openharmony/drivers_hdf_core
https://github.com/openharmony/kernel_linux_patches

The audited patches tree lists 4.19/5.10/6.6, not 6.18. This bounded observation
requires forward-port work; it is not evidence that no external 6.18 work exists.
Android kernel module presence is not a native Harmony hardware implementation.
HDF integration and userspace HDI services need separate version/ABI testing.

Linux module preparation and Module.symvers requirements:
https://docs.kernel.org/kbuild/modules.html

Licensing: upstream lacks a top-level license declaration in its integration
repo. Keep it as an attributed dependency rather than relicensing its scripts.
Kernel/driver files retain individual notices. Do not commit donor firmware.
