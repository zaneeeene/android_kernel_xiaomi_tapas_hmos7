# SPDX-License-Identifier: MIT
"""Execute the real provider hooks against exact offline source snapshots."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('pdr_overlay_test', ROOT / 'tools/kernel_stack.py')
k = importlib.util.module_from_spec(spec); spec.loader.exec_module(k)


class PdrIntegrationTests(unittest.TestCase):
    def test_both_modes_hook_after_resets_before_build_and_execute_real_source_patches(self):
        for native in (False, True):
            with self.subTest(native=native), tempfile.TemporaryDirectory(prefix='pdr-hooks-') as tmp:
                root = Path(tmp); overlay, _ = k.prepare_overlay(root, native_abi=native)
                gki = (overlay / 'kernel-6.18/k618_gki.sh').read_text()
                soc = (overlay / 'kernel-6.18/k618_soc_build.sh').read_text()
                self.assertLess(gki.index('hmos_pdr_build.py'), gki.index('$M gki_defconfig'))
                self.assertLess(soc.index('k618_soc_kbuild.py copies'), soc.index('hmos_pdr_build.py'))
                self.assertLess(soc.index('hmos_pdr_build.py'), soc.index('olddefconfig'))
                self.assertEqual('apply --kernel' in gki, native)
                for provider, script in (('ack', gki), ('soc', soc)):
                    source = root / provider
                    shutil.copytree(ROOT / 'patches/pdr/preimages' / provider, source)
                    line, = [line for line in script.splitlines() if line.startswith('python3 "$K618_DIR/hmos_pdr_build.py"')]
                    env = dict(os.environ, K618_DIR=str(overlay / 'kernel-6.18'), W=str(root / 'ws'), S=str(source))
                    if provider == 'ack':
                        (root / 'ws').mkdir(); source.rename(root / 'ws/common'); source = root / 'ws/common'
                    result = subprocess.run(['bash','-c',line+'\nprintf "COMPILE_NEXT\\n"\n'], env=env, capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('COMPILE_NEXT', result.stdout)
                    self.assertTrue((source / '.hmos-pdr-source.json').is_file())
                    (source / 'include/linux/soc/qcom/pdr.h').write_text('invalidated source\n')
                    result = subprocess.run(['bash','-c',line+'\nprintf "COMPILE_NEXT\\n"\n'], env=env, capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 1)
                    self.assertNotIn('COMPILE_NEXT', result.stdout)
                for name in ('k618_gki.sh','k618_soc_build.sh'):
                    subprocess.run(['bash','-n',str(overlay / 'kernel-6.18' / name)], check=True)

    def test_every_copied_provider_input_and_script_is_hash_checked_before_reuse(self):
        pdr, manifest, identity = k.load_pdr_port()
        names = ['kernel-6.18/hmos_pdr_build.py','kernel-6.18/k618_soc_build.sh','patches/pdr/manifest.json']
        names += ['patches/pdr/'+item['patch']['path'] for item in manifest['providers'].values()]
        for name in names:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                overlay, _ = k.prepare_overlay(tmp, native_abi=False)
                marker = json.loads((overlay / '.hmos-overlay.json').read_text())
                self.assertEqual(marker['pdr_manifest_sha256'], identity)
                self.assertEqual(marker['pdr_tool_sha256'], k.digest(ROOT / 'tools/pdr_build.py'))
                (overlay / name).write_text('modified')
                with self.assertRaisesRegex(ValueError, 'modified'): k.prepare_overlay(tmp, native_abi=False)

    def test_native_series_declares_separate_common_requirement_without_changing_eight_patches(self):
        record, identity = k.load_stack(k.STACK)
        self.assertEqual(len(record['patches']), 8)
        self.assertEqual(record['required_common_provider'], k.common_provider_requirement())
        historical = json.loads((ROOT / 'provenance/native-kernel-47799487292.json').read_text())
        self.assertNotEqual(identity, historical['stack_sha256'])
        self.assertEqual(record['patches'], [{'path':p['path'],'sha256':p['sha256']} for p in historical['patches']])

    def test_baseline_workflow_retains_six_complete_provider_members_and_manifest_identity(self):
        text = (ROOT / '.github/workflows/kernel-baseline.yml').read_text()
        self.assertIn("for provider_root in (root / 'k618/ws/common', root / 'k618/soc')", text)
        for name in ('.hmos-pdr-source.json','drivers/soc/qcom/pdr_interface.c','include/linux/soc/qcom/pdr.h'):
            self.assertIn(name,text)
        self.assertIn("'required_common_provider': {'manifest': 'patches/pdr/manifest.json', 'sha256': pdr_identity}",text)
        self.assertLess(text.index("pdr_dest = dest / 'common-provider'"), text.index('sums = []'))


if __name__ == '__main__': unittest.main()
