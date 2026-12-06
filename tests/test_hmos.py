# SPDX-License-Identifier: MIT
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('hmos', Path(__file__).resolve().parents[1] / 'tools/hmos.py')
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)


def elf(machine=183, bits=64):
    data = bytearray(64 if bits == 64 else 52)
    data[:7] = bytes.fromhex('7f454c46') + bytes([2 if bits == 64 else 1, 1, 1])
    struct.pack_into('<H', data, 18, machine)
    return data


class EvidenceTests(unittest.TestCase):

    def test_real_host_elf_independent_of_fixture(self):
        import sys
        executable = Path(sys.executable).resolve()
        if executable.read_bytes()[:4] != bytes.fromhex('7f454c46'):
            self.skipTest('Host Python is not an ELF executable')
        report = h.elf_info(executable)
        self.assertIn(report['bits'], (32, 64))
        self.assertTrue(report['machine'] > 0)
        self.assertTrue(report['interpreters'])

    def test_marker_matches_upstream_bytes(self):
        # Bootstrap uses ordinary write_text with a newline, not a backslash-n.
        self.assertEqual(h.MARKER.encode().hex(),
                         '50696e6e656420757073747265616d20696e707574207265636f6e737472756374696f6e0a')

    def test_elf_aarch64(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'elf'; p.write_bytes(elf())
            self.assertEqual(h.elf_info(p), {'bits': 64, 'machine': 183, 'endianness': 'little', 'interpreters': []})

    def test_truncated_and_invalid_program_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'elf'; p.write_bytes(b'\x7fELF')
            with self.assertRaises(ValueError): h.elf_info(p)
            data = elf(); struct.pack_into('<Q', data, 32, 64); struct.pack_into('<HH', data, 54, 56, 2)
            p.write_bytes(data)
            with self.assertRaises(ValueError): h.elf_info(p)

    def test_elf_interpreter(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = elf(); data.extend(bytes(56)); name = b'/lib/ld-musl-aarch64.so.1\0'
            struct.pack_into('<Q', data, 32, 64); struct.pack_into('<HH', data, 54, 56, 1)
            struct.pack_into('<I', data, 64, 3); struct.pack_into('<Q', data, 72, 120)
            struct.pack_into('<Q', data, 96, len(name)); data.extend(name)
            p = Path(tmp) / 'elf'; p.write_bytes(data)
            self.assertEqual(h.elf_info(p)['interpreters'], ['/lib/ld-musl-aarch64.so.1'])

    def test_non_elf_and_elf32(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'file'; p.write_text('hello')
            self.assertIsNone(h.elf_info(p))
            p.write_bytes(elf(machine=40, bits=32))
            self.assertEqual(h.elf_info(p)['bits'], 32)

    def test_wrong_device_rejected(self):
        h.require_tapas('tapas\n')
        for device in ('topaz', 'dodge', '', 'tapas_global'):
            with self.assertRaises(ValueError): h.require_tapas(device)

    def test_unsafe_build_roots(self):
        for p in ('/', str(Path.home()), str(h.ROOT), str(h.ROOT / 'out'), '/mnt/hmos', 'relative', '/tmp/with space'):
            with self.assertRaises(ValueError): h.build_root(p)

    def test_nonempty_root_needs_exact_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp); (p / 'precious.txt').write_text('keep')
            with self.assertRaises(ValueError): h.build_root(str(p))
            (p / '.tapas-k618-upstream').write_text('wrong')
            with self.assertRaises(ValueError): h.build_root(str(p))
            (p / '.tapas-k618-upstream').write_text(h.MARKER)
            self.assertEqual(h.build_root(str(p)), p.resolve())

    def test_kernel_missing_outputs_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError): h.audit_kernel(tmp)

    def test_donor_version_hash_and_unverified_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); extracted = root / 'extract'; extracted.mkdir()
            (extracted / 'init').write_bytes(elf())
            package = root / 'package'; package.write_bytes(b'fixture')
            meta = {'product': 'HarmonyOS', 'major': 7, 'build_id': 'test-fixture',
                    'source': 'fixture-only', 'package_path': str(package),
                    'package_sha256': hashlib.sha256(b'fixture').hexdigest()}
            m = root / 'metadata.json'; m.write_text(json.dumps(meta))
            report = h.donor(extracted, m)
            self.assertFalse(report['authenticity_verified'])
            self.assertFalse(report['extraction_link_verified'])
            self.assertFalse(report['harmonyos7_compatibility_verified'])
            self.assertEqual(len(report['elfs']), 1)
            meta['major'] = 5; m.write_text(json.dumps(meta))
            with self.assertRaises(ValueError): h.donor(extracted, m)
            meta['major'] = 7; meta['package_sha256'] = '0' * 64; m.write_text(json.dumps(meta))
            with self.assertRaises(ValueError): h.donor(extracted, m)

    def test_doctor_rejects_arm_builder(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(h.platform, 'machine', return_value='aarch64'):
            self.assertEqual(h.doctor(tmp)['status'], 'blocked')


class BuildRegressionTests(unittest.TestCase):
    def test_symlink_build_root_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); real = root / 'real'; real.mkdir()
            (real / '.tapas-k618-upstream').write_text(h.MARKER)
            link = root / 'link'; link.symlink_to(real, target_is_directory=True)
            with self.assertRaises(ValueError): h.build_root(str(link))

    def test_reject_wrong_fetched_source_commit(self):
        spec = {'repositories': [{'name': 'ACK', 'path': 'common', 'revision': 'a' * 40}]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'common').mkdir()
            with patch.object(h, 'input_spec', return_value=spec), patch.object(h, 'command', return_value='b' * 40):
                with self.assertRaises(ValueError): h.validate_inputs(root)
            with patch.object(h, 'input_spec', return_value=spec), patch.object(h, 'command', return_value='a' * 40):
                self.assertEqual(len(h.validate_inputs(root)), 1)

    def test_patched_soc_uses_tree_identity(self):
        spec = {'repositories': [{'name': 'soc', 'path': 'soc', 'revision': 'a' * 40, 'target_tree': 'c' * 40}]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'soc').mkdir()
            with patch.object(h, 'input_spec', return_value=spec), patch.object(h, 'command', return_value='c' * 40) as cmd:
                h.validate_inputs(root)
                self.assertEqual(cmd.call_args.args[0][-1], 'HEAD^{tree}')

    def test_source_overrides_not_inherited(self):
        with patch.dict(h.os.environ, {'KSU_REF': 'bad', 'SUSFS_REF': 'bad', 'TP_SOURCE': '/wrong', 'SM6225_POWER': '0'}):
            env = h.build_environment(Path('/srv/build'))
        self.assertNotEqual(env['KSU_REF'], 'bad')
        self.assertNotEqual(env['SUSFS_REF'], 'bad')
        self.assertNotIn('TP_SOURCE', env)
        self.assertEqual(env['SM6225_POWER'], '1')

    def test_vendor_coverage_cannot_pass_when_missing(self):
        h.require_coverage({'stock_entries': 3, 'missing_count': 0, 'missing': []})
        for record in ({}, {'stock_entries': 0, 'missing_count': 0, 'missing': []},
                       {'stock_entries': 3, 'missing_count': 1, 'missing': ['camera.ko']}):
            with self.assertRaises(ValueError): h.require_coverage(record)

    def test_media_runs_before_vendor_expansion(self):
        workflow = (h.ROOT / '.github/workflows/kernel-baseline.yml').read_text()
        self.assertLess(workflow.index('kernel media'), workflow.index('kernel vendor-modules'))


if __name__ == '__main__': unittest.main()
