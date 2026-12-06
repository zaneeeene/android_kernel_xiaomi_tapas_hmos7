# Project instructions

Read docs/REQUIREMENTS.md and sources.lock.json before changing scope.
The product target is commercial Huawei HarmonyOS 7 on Redmi Note 12 4G tapas.
Never relabel HarmonyOS 5/5.1, Android or OpenHarmony as that completed target.
Keep baseline compile, Harmony integration compile and physical runtime evidence
separate. Do not promote unverified driver rows to working. Never add security
fake-success stubs. Do not commit firmware, captured device properties or tokens.
Use reviewed patches; keep the upstream submodule pinned and pristine.
A kernel baseline build cannot certify HarmonyOS 7 compatibility.
Run python3 tools/hmos.py check and python3 -B -m unittest discover -s tests -v.
No phone writes are authorized by a source-development request alone.
