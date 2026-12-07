# SPDX-License-Identifier: MIT
"""Exercise the generated audio entry point without a compiler or kernel run."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('audio_overlay', ROOT / 'tools/kernel_stack.py')
k = importlib.util.module_from_spec(spec)
spec.loader.exec_module(k)


class AudioIntegrationTests(unittest.TestCase):
    def test_audio_action_requires_resource_boundary_and_passes_exact_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            overlay, _ = k.prepare_overlay(root, native_abi=False)
            script = overlay / 'scripts/tapas-audio.sh'
            subprocess.run(['bash', '-n', str(script)], check=True)
            receipt = root / 'audio-test-args.json'
            # This fixture records invocation only; no make, source fetch or
            # target binary is run by the integration test.
            (overlay / 'kernel-6.18/hmos_audio_build.py').write_text(
                'import json, os, pathlib, sys\n'
                'pathlib.Path(os.environ["AUDIO_TEST_ARGS"]).write_text(json.dumps(sys.argv[1:]))\n')
            (overlay / 'scripts/project-env.sh').write_text(
                'PROJECT_ROOT="' + str(overlay) + '"\nexport PROJECT_ROOT\n')
            env = dict(os.environ, BUILD_ROOT=str(root), JOBS='3',
                       AUDIO_TEST_ARGS=str(receipt))
            env.pop('K618_LIMITS_VERIFIED', None)
            result = subprocess.run(['bash', str(script)], env=env,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(receipt.exists())
            env['K618_LIMITS_VERIFIED'] = '1'
            result = subprocess.run(['bash', str(script)], env=env,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(receipt.read_text()),
                             ['run', '--build-root', str(root), '--integration',
                              str(k.SUB), '--jobs', '3'])
            wrapper = (overlay / 'scripts/run-limited.sh').read_text()
            self.assertEqual(wrapper.count('vendor-modules|tapas-media|tapas-audio|'), 2)
            self.assertNotIn('gate4.sh', script.read_text())

    def test_audio_tool_and_script_are_hash_checked_before_overlay_reuse(self):
        selected = json.loads((ROOT / 'patches/audio/active-series.json').read_text())
        names = ['kernel-6.18/hmos_audio_build.py', 'scripts/tapas-audio.sh',
                 'patches/audio/active-series.json']
        names += ['patches/audio/' + item['path'] for item in selected['patches']]
        for name in names:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                overlay, _ = k.prepare_overlay(tmp, native_abi=False)
                receipt = json.loads((overlay / '.hmos-overlay.json').read_text())
                self.assertEqual(receipt['audio_tool_sha256'], k.digest(ROOT / 'tools/audio_build.py'))
                self.assertEqual(receipt['generated_scripts'][name], k.digest(overlay / name))
                (overlay / name).write_text('changed')
                with self.assertRaisesRegex(ValueError, 'modified'):
                    k.prepare_overlay(tmp, native_abi=False)

    def test_copied_audio_tool_loads_only_its_copied_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            overlay, _ = k.prepare_overlay(tmp, native_abi=False)
            spec = importlib.util.spec_from_file_location(
                'copied_audio_port', overlay / 'kernel-6.18/hmos_audio_build.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.PORT_SPEC, overlay / 'patches/audio')
            record, identity = module.load_port_series()
            receipt = json.loads((overlay / '.hmos-overlay.json').read_text())
            self.assertEqual(receipt['audio_port_sha256'], identity)
            self.assertEqual(record, json.loads((ROOT / 'patches/audio/active-series.json').read_text()))

    def test_hosted_audio_scope_builds_vendor_first_and_audits_last(self):
        text = (ROOT / '.github/workflows/kernel-baseline.yml').read_text()
        self.assertIn('          - audio\n', text)
        self.assertIn("inputs.scope == 'vendor-modules' || inputs.scope == 'audio' || inputs.scope == 'full'", text)
        self.assertLess(text.index('kernel vendor-modules'), text.index('kernel audio'))
        self.assertLess(text.index('kernel audio'), text.index('tools/hmos.py audit-kernel'))

    def test_hosted_collector_keeps_actual_audio_symvers_and_unpublished_module_evidence(self):
        text = (ROOT / '.github/workflows/kernel-baseline.yml').read_text()
        block = text.split('      - name: Collect Image, modules and diagnostics\n', 1)[1]
        script = textwrap.dedent(re.search(
            r"(?ms)^          /usr/bin/python3 - <<'PY'\n(.*?)^          PY$", block)[1])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / 'build'; dest = Path(temporary) / 'artifact'; dest.mkdir()
            attempt = root / 'k618/audio-attempts/attempt-fixture'
            source = attempt / 'audio-kernel'; source.mkdir(parents=True)
            # Explicit non-ELF evidence tests collection, never module validity.
            (source / 'partial.ko').write_bytes(b'fixture partial output; never loaded')
            (source / 'Module.symvers').write_text('fixture symbol table\n')
            (source / 'modules.order').write_text(str(source / 'partial.ko') + '\n')
            failed = {'status': 'compile-failed', 'all_required_modules_compiled': False}
            (attempt / 'result.json').write_text(json.dumps(failed))
            (root / 'tapas-audio-report.json').write_text(json.dumps(failed))
            env = dict(os.environ, BUILD_ROOT=str(root), ARTIFACTS=str(dest), BUILD_SCOPE='audio',
                       GITHUB_SHA='a' * 40, GITHUB_RUN_ID='123',
                       GITHUB_REPOSITORY='fixture/tapas', NATIVE_ABI='true')
            subprocess.run([sys.executable, '-c', script], cwd=ROOT, env=env,
                           check=True, capture_output=True, text=True)
            prefix = 'build/k618/audio-attempts/attempt-fixture/'
            self.assertEqual((dest / (prefix + 'audio-kernel/Module.symvers')).read_bytes(),
                             (source / 'Module.symvers').read_bytes())
            self.assertEqual((dest / (prefix + 'audio-kernel/modules.order')).read_bytes(),
                             (source / 'modules.order').read_bytes())
            self.assertEqual(json.loads((dest / 'build/tapas-audio-report.json').read_text()), failed)
            self.assertEqual(json.loads((dest / (prefix + 'result.json')).read_text()), failed)
            with tarfile.open(dest / 'rebuilt-modules.tar.gz', 'r:gz') as archive:
                member, = archive.getmembers()
                self.assertEqual(member.name, 'k618/audio-attempts/attempt-fixture/audio-kernel/partial.ko')
                self.assertEqual(archive.extractfile(member).read(), (source / 'partial.ko').read_bytes())
            for line in (dest / 'SHA256SUMS').read_text().splitlines():
                expected, name = line.split('  ', 1)
                self.assertEqual(hashlib.sha256((dest / name).read_bytes()).hexdigest(), expected)


if __name__ == '__main__':
    unittest.main()
