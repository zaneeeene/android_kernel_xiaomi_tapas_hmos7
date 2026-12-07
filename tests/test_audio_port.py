# SPDX-License-Identifier: MIT
"""Real patch application/readback checks; no kernel or audio hardware runs."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('audio_source_port', ROOT / 'tools/audio_build.py')
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


class AudioPortTests(unittest.TestCase):
    def fixture(self, base):
        source, selected = base / 'source', base / 'selected'
        source.mkdir(); selected.mkdir()
        (source / 'driver.c').write_text('old interface\n')
        (source / 'untouched.c').write_text('preserved bytes\n')
        data = ('--- a/driver.c\n+++ b/driver.c\n@@ -1 +1 @@\n'
                '-old interface\n+reviewed interface\n')
        (selected / '0001-port-6.18.patch').write_text(data)
        import hashlib
        sha = lambda text: hashlib.sha256(text.encode()).hexdigest()
        manifest = {'schema': 1, 'source_commit': a.OPLUS, 'source_subtree': a.AUDIO,
                    'ack_commit': a.ACK, 'after_scope_edits': 4,
                    'patches': [{'path': '0001-port-6.18.patch', 'sha256': sha(data)}],
                    'files': {'driver.c': {'before_sha256': sha('old interface\n'),
                                          'after_sha256': sha('reviewed interface\n')}}}
        self.save(selected, manifest)
        return source, selected, manifest

    def save(self, selected, manifest):
        (selected / 'active-series.json').write_text(json.dumps(manifest))

    def test_actual_application_under_ignored_outer_git_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            outer = Path(temporary)
            subprocess.run(['git', 'init', '-q', str(outer)], check=True, capture_output=True)
            (outer / '.gitignore').write_text('ignored/\n')
            base = outer / 'ignored'; base.mkdir()
            source, selected, manifest = self.fixture(base)
            untouched = a.digest(source / 'untouched.c')
            result = a.apply_port(source, selected)
            self.assertEqual((source / 'driver.c').read_text(), 'reviewed interface\n')
            self.assertEqual(a.digest(source / 'untouched.c'), untouched)
            self.assertTrue(result['complete_source_inventory_verified'])
            self.assertEqual(result['verified_files'], manifest['files'])
            self.assertFalse(result['kernel_compile_verified'])
            self.assertFalse(result['hardware_runtime_verified'])
            self.assertFalse((source / '.git').exists())
            self.assertEqual(list(base.glob('.audio-patch-git-*')), [])

    def test_input_drift_and_reapplication_rejected_before_write(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, selected, _ = self.fixture(Path(temporary))
            (source / 'driver.c').write_text('foreign source\n')
            with self.assertRaisesRegex(ValueError, 'input checksum'):
                a.apply_port(source, selected)
            self.assertEqual((source / 'driver.c').read_text(), 'foreign source\n')
            (source / 'driver.c').write_text('old interface\n')
            a.apply_port(source, selected)
            with self.assertRaisesRegex(ValueError, 'input checksum'):
                a.apply_port(source, selected)

    def test_noop_git_success_cannot_satisfy_final_readback(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, selected, _ = self.fixture(Path(temporary))
            completed = subprocess.CompletedProcess([], 0, stdout='', stderr='')
            with patch.object(a.subprocess, 'run', return_value=completed):
                with self.assertRaisesRegex(ValueError, 'final source mismatch'):
                    a.apply_port(source, selected)

    def test_unlisted_source_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, selected, manifest = self.fixture(Path(temporary))
            p = selected / manifest['patches'][0]['path']
            p.write_text(p.read_text() + '--- a/untouched.c\n+++ b/untouched.c\n@@ -1 +1 @@\n'
                         '-preserved bytes\n+unreviewed change\n')
            manifest['patches'][0]['sha256'] = a.digest(p)
            self.save(selected, manifest)
            with self.assertRaisesRegex(ValueError, 'final source mismatch: untouched.c'):
                a.apply_port(source, selected)

    def test_changed_patch_bytes_and_symlink_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, selected, manifest = self.fixture(Path(temporary))
            p = selected / manifest['patches'][0]['path']
            original = p.read_bytes(); p.write_bytes(original + b'\n')
            with self.assertRaisesRegex(ValueError, 'patch checksum'):
                a.apply_port(source, selected)
            p.write_bytes(original)
            other = selected / 'same-bytes'; other.write_bytes(original)
            p.unlink(); p.symlink_to(other.name)
            with self.assertRaisesRegex(ValueError, 'patch checksum'):
                a.apply_port(source, selected)

    def test_source_target_pins_and_path_scope_are_required(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, selected, original = self.fixture(Path(temporary))
            for key, value in [('source_commit', '0' * 40), ('ack_commit', '0' * 40),
                               ('source_subtree', 'different'), ('after_scope_edits', 3)]:
                manifest = dict(original, **{key: value}); self.save(selected, manifest)
                with self.assertRaisesRegex(ValueError, 'source/target selection'):
                    a.apply_port(source, selected)
            for name in ('../outside.c', '/absolute.c', 'a/../driver.c', '.git/config', 'a//b.c'):
                manifest = dict(original, files={name: original['files']['driver.c']})
                self.save(selected, manifest)
                with self.assertRaisesRegex(ValueError, 'source path'):
                    a.apply_port(source, selected)

    def test_selected_manifest_and_patch_bytes_are_exact(self):
        manifest, identity = a.load_port_series()
        self.assertEqual(identity, a.digest(a.PORT_SPEC / 'active-series.json'))
        self.assertFalse(manifest['kernel_compile_verified'])
        self.assertFalse(manifest['hardware_runtime_verified'])
        mixer = json.loads((a.PORT_SPEC / 'series.json').read_text())
        self.assertEqual(manifest['patches'][:2], mixer['patches'])
        for item in mixer['upstream_files']:
            self.assertEqual(manifest['files'][item['path']]['after_sha256'],
                             item['after_series_sha256'])


if __name__ == '__main__':
    unittest.main()
