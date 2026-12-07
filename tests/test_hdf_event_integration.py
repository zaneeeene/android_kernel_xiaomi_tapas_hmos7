# SPDX-License-Identifier: MIT
"""Verify the active event layers and final source; no kernel is executed."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_hdf_stack import added_files
from test_hdf_reply_security import function

ROOT = Path(__file__).resolve().parents[1]
STACK = ROOT / 'patches/linux-6.18'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class HdfEventIntegrationTests(unittest.TestCase):
    def test_active_copies_match_reviewed_layers_and_exact_final_source(self):
        record = json.loads((STACK / 'hdf-events-integration.json').read_text())
        series = json.loads((STACK / 'series.json').read_text())
        self.assertEqual(len(series['patches']), 8)
        self.assertEqual(series['patches'][2], record['base_hdf_patch'])
        layers = record['layers']
        self.assertEqual(len(layers), 4)
        self.assertEqual(series['patches'][4:], [
            {'path': Path(item['active_path']).name, 'sha256': item['sha256']} for item in layers])
        base = added_files((STACK / record['base_hdf_patch']['path']).read_text())
        self.assertEqual(len(base), 173)
        with tempfile.TemporaryDirectory() as temporary:
            tree = Path(temporary)
            subprocess.run(['git', 'init', '-q', str(tree)], check=True, capture_output=True)
            for name, data in base.items():
                path = tree / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            for item in layers:
                source, active = ROOT / item['source_path'], ROOT / item['active_path']
                self.assertEqual(source.read_bytes(), active.read_bytes())
                self.assertEqual(digest(active), item['sha256'])
                for flags in (['--check'], []):
                    subprocess.run(['git', '-C', str(tree), 'apply', *flags,
                                    '--whitespace=error-all', str(active)],
                                   check=True, capture_output=True, timeout=15)
            actual = {path.relative_to(tree).as_posix(): path
                      for path in (tree / 'drivers/hdf').rglob('*') if path.is_file()}
            self.assertEqual(set(actual), set(record['files']))
            self.assertEqual(len(actual), record['final_hdf_file_count'])
            unchanged = 0
            for name, path in actual.items():
                self.assertEqual(digest(path), record['files'][name]['sha256'], name)
                self.assertEqual(path.stat().st_size, record['files'][name]['bytes'], name)
                unchanged += name in base and path.read_bytes() == base[name]
            self.assertEqual(unchanged, record['unchanged_base_hdf_files'])
            self.assertEqual(unchanged, 170)
            vnode = 'drivers/hdf/framework/core/adapter/vnode/src/hdf_vnode_adapter.c'
            for name in ('HdfKIoServiceDispatch', 'EventDataProcess'):
                self.assertEqual(function((tree / vnode).read_text(), name),
                                 function(base[vnode].decode(), name))

    def test_source_abi_rebuild_cost_and_runtime_boundary_remain_explicit(self):
        record = json.loads((STACK / 'hdf-events-integration.json').read_text())
        self.assertEqual(record['source_abi_change']['aarch64_before_bytes'], 16)
        self.assertEqual(record['source_abi_change']['aarch64_after_bytes'], 24)
        self.assertTrue(record['source_abi_change']['requires_all_kernel_hdf_consumers_rebuilt'])
        for name in ('kernel_compile_verified', 'kernel_runtime_verified',
                     'commercial_harmonyos7_abi_verified', 'physical_tapas_tested'):
            self.assertFalse(record[name])

    def test_historical_four_patch_receipt_cannot_admit_the_current_stack(self):
        checkpoint = json.loads((ROOT / 'provenance/native-kernel-47777240874.json').read_text())
        series = json.loads((STACK / 'series.json').read_text())
        self.assertEqual(len(checkpoint['patches']), 4)
        spec = importlib.util.spec_from_file_location('integration_native_vm', ROOT / 'tools/native_vm.py')
        vm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vm)
        with tempfile.TemporaryDirectory() as temporary:
            tree = Path(temporary)
            config = tree / '.config'
            symbols = set(vm.REQUIRED_CONFIG) | set(series['config'])
            config.write_text(''.join('CONFIG_' + name + '=y\n' for name in sorted(symbols))
                              + 'CONFIG_ANDROID_BINDER_DEVICES="binder,hwbinder,vndbinder"\n'
                              + ''.join('# CONFIG_' + name + ' is not set\n'
                                        for name in series['config_disable']))
            marker = tree / '.hmos-native-stack.json'
            marker.write_text(json.dumps({'schema': 1,
                'base_ack_commit': checkpoint['ack_commit'],
                'stack_sha256': checkpoint['stack_sha256'], 'patches': checkpoint['patches']}))
            with self.assertRaisesRegex(ValueError, 'reviewed current stack'):
                vm.verify_native(config, marker)


if __name__ == '__main__':
    unittest.main()
