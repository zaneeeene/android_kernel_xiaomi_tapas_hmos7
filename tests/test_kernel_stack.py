# SPDX-License-Identifier: MIT
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('kernel_stack', Path(__file__).resolve().parents[1] / 'tools/kernel_stack.py')
k = importlib.util.module_from_spec(spec)
spec.loader.exec_module(k)


class KernelStackTests(unittest.TestCase):
    def fixture(self, root):
        tree = root / 'kernel'; tree.mkdir()
        def git(*args):
            return subprocess.run(['git', '-C', str(tree), *args], check=True, text=True, capture_output=True).stdout.strip()
        git('init', '-q')
        git('config', 'user.name', 'Patch fixture')
        git('config', 'user.email', 'fixture@invalid')
        (tree / 'file').write_text('original\n')
        git('add', 'file'); git('commit', '-qm', 'fixture base')
        base = git('rev-parse', 'HEAD')
        (tree / 'file').write_text('native-interface\n')
        patch = git('diff') + '\n'
        git('checkout', '--', 'file')
        stack = root / 'stack'; stack.mkdir()
        patch_path = stack / '0001-fixture.patch'; patch_path.write_text(patch)
        record = {'schema': 1, 'base_ack_commit': base, 'compatibility_scope': 'test fixture only',
                  'patches': [{'path': patch_path.name, 'sha256': hashlib.sha256(patch_path.read_bytes()).hexdigest()}],
                  'config': ['ACCESS_TOKENID', 'BINDER_SENDER_INFO']}
        (stack / 'series.json').write_text(json.dumps(record))
        return tree, stack, record

    def test_apply_and_idempotence_and_honest_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, stack, _ = self.fixture(Path(tmp))
            result = k.apply_stack(tree, stack)
            self.assertEqual((tree / 'file').read_text(), 'native-interface\n')
            self.assertEqual(result['patches'][0]['outcome'], 'applied')
            self.assertFalse(result['harmonyos7_abi_verified'])
            self.assertFalse(result['harmonyos7_boot_verified'])
            self.assertEqual(k.apply_stack(tree, stack)['patches'][0]['outcome'], 'already-applied')

    def test_wrong_patch_bytes_rejected_before_application(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, stack, record = self.fixture(Path(tmp))
            (stack / record['patches'][0]['path']).write_text('tampered')
            with self.assertRaises(ValueError): k.apply_stack(tree, stack)
            self.assertEqual((tree / 'file').read_text(), 'original\n')

    def test_wrong_base_and_path_escape_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, stack, record = self.fixture(Path(tmp))
            with self.assertRaises(ValueError): k.load_stack(stack, '0' * 40)
            record['patches'][0]['path'] = '../escaped.patch'
            (stack / 'series.json').write_text(json.dumps(record))
            with self.assertRaises(ValueError): k.apply_stack(tree, stack)

    def test_incompatible_tree_refuses_to_fake_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, stack, _ = self.fixture(Path(tmp))
            (tree / 'file').write_text('different content\n')
            with self.assertRaises(ValueError): k.apply_stack(tree, stack)
            self.assertFalse((tree / '.hmos-native-stack.json').exists())

    def test_kconfig_dependency_drop_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); _, stack, record = self.fixture(root)
            record['config_disable'] = ['ANDROID_BINDER_IPC_RUST']
            (stack / 'series.json').write_text(json.dumps(record))
            config = root / '.config'; config.write_text('CONFIG_ACCESS_TOKENID=y\n')
            with self.assertRaises(ValueError): k.verify_config(config, stack)
            config.write_text('CONFIG_ACCESS_TOKENID=y\nCONFIG_BINDER_SENDER_INFO=y\n')
            self.assertFalse(k.verify_config(config, stack)['harmonyos7_abi_verified'])
            config.write_text(config.read_text() + 'CONFIG_ANDROID_BINDER_IPC_RUST=y\n')
            with self.assertRaises(ValueError): k.verify_config(config, stack)

    def test_overlay_preserves_upstream_and_checks_final_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); _, stack, record = self.fixture(root)
            lock = json.loads((k.ROOT / 'sources.lock.json').read_text())
            record['base_ack_commit'] = lock['kernel_integration']['ack_commit']
            (stack / 'series.json').write_text(json.dumps(record))
            original = k.digest(k.SUB / 'kernel-6.18/k618_gki.sh')
            destination, identity = k.prepare_overlay(root, stack)
            content = (destination / 'kernel-6.18/k618_gki.sh').read_text()
            self.assertIn('apply --kernel', content)
            self.assertIn('verify-config --config', content)
            self.assertIn('|| exit 1', content)
            self.assertLess(content.index('apply --kernel'), content.index('$M gki_defconfig'))
            self.assertGreater(content.index('verify-config --config'), content.index('$M olddefconfig'))
            self.assertEqual(original, k.digest(k.SUB / 'kernel-6.18/k618_gki.sh'))
            self.assertEqual(k.prepare_overlay(root, stack), (destination, identity))

    def test_shell_content_not_allowed_in_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, stack, record = self.fixture(Path(tmp))
            record['config'] = ['TOKEN;touch /tmp/x']
            (stack / 'series.json').write_text(json.dumps(record))
            with self.assertRaises(ValueError): k.load_stack(stack)
