# SPDX-License-Identifier: MIT
"""Exact public PDR source preparation for host-only admission fixtures.

This creates real source receipts, never a compiled kernel/module/runtime claim.
Image/ELF/console fixtures in callers remain explicitly synthetic host inputs.
"""
import importlib.util
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('admission_pdr_fixture', ROOT / 'tools/pdr_build.py')
pdr = importlib.util.module_from_spec(spec); spec.loader.exec_module(pdr)


def add_requirement(marker, stack):
    marker['required_common_provider'] = stack['required_common_provider']
    marker['common_provider_source_verified'] = False
    return marker


def provider_artifact(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    manifest, _ = pdr.load_manifest()
    (root / 'common-provider').mkdir()
    for name in ['manifest.json'] + [v['patch']['path'] for v in manifest['providers'].values()]:
        shutil.copyfile(pdr.SPEC / name, root / 'common-provider' / name)
    for provider, relative in [('ack','build/k618/ws/common'),('soc','build/k618/soc')]:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(pdr.SPEC / 'preimages' / provider, target)
        pdr.prepare(provider, target)
    return root
