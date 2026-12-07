# SPDX-License-Identifier: MIT
"""Exercise the exact workflow admission scripts without downloads or VM execution."""
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest
from unittest.mock import patch
from pdr_fixture import provider_artifact, add_requirement

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/native-vm.yml'


def script(name):
    text = WORKFLOW.read_text()
    return textwrap.dedent(text.split('          # BEGIN ' + name + '\n', 1)[1]
                          .split('          # END ' + name, 1)[0])


class VmWorkflowTests(unittest.TestCase):
    repository = 'example/tapas'
    run_id = '123456'
    source_sha = 'a' * 40

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.evidence = self.root / 'evidence'
        self.evidence.mkdir()
        self.candidate = self.root / 'candidate'
        self.candidate.mkdir()
        self.environment = {
            'VM_EVIDENCE': str(self.evidence), 'CANDIDATE_DIR': str(self.candidate),
            'SOURCE_RUN_ID': self.run_id, 'GITHUB_REPOSITORY': self.repository,
            'GITHUB_WORKSPACE': str(ROOT), 'GITHUB_SHA': 'b' * 40,
            'GITHUB_OUTPUT': str(self.root / 'outputs'),
        }
        self.source = {
            'id': int(self.run_id), 'repository': {'full_name': self.repository},
            'head_repository': {'full_name': self.repository},
            'path': '.github/workflows/kernel-baseline.yml', 'event': 'workflow_dispatch',
            'status': 'completed', 'conclusion': 'success', 'head_sha': self.source_sha,
            'run_attempt': 1,
        }
        self.artifact = {
            'id': 789, 'name': f'baseline-gate4-{self.run_id}-not-a-rom',
            'expired': False, 'size_in_bytes': 123,
            'workflow_run': {'id': int(self.run_id), 'head_sha': self.source_sha},
        }

    def execute(self, name):
        with patch.dict(os.environ, self.environment), redirect_stdout(io.StringIO()):
            exec(compile(script(name), str(WORKFLOW) + ':' + name, 'exec'),
                 {'__name__': '__main__'})

    def select(self, artifacts=None):
        (self.evidence / 'source-run.json').write_text(json.dumps(self.source))
        pages = [{'artifacts': [self.artifact] if artifacts is None else artifacts}]
        (self.evidence / 'source-artifacts.json').write_text(json.dumps(pages))
        self.execute('source-run-verifier')

    def write_file(self, name, data):
        path = self.candidate / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def checksums(self):
        lines = []
        for path in sorted(self.candidate.rglob('*')):
            if path.is_file() and path.name != 'SHA256SUMS':
                lines.append(hashlib.sha256(path.read_bytes()).hexdigest()
                             + '  ' + path.relative_to(self.candidate).as_posix() + '\n')
        (self.candidate / 'SHA256SUMS').write_text(''.join(lines))

    def candidate_fixture(self):
        self.select()
        scope = {'scope': 'gate4', 'commit': self.source_sha, 'run_id': self.run_id,
                 'repository': self.repository, 'workflow': 'kernel-baseline.yml',
                 'native_abi_candidate': True}
        scope['required_common_provider'] = {'manifest':'patches/pdr/manifest.json','sha256':hashlib.sha256((ROOT/'patches/pdr/manifest.json').read_bytes()).hexdigest()}
        self.write_file('run-scope.json', json.dumps(scope))
        manifest = ROOT / 'patches/linux-6.18/series.json'
        stack = json.loads(manifest.read_text())
        marker = {'schema': 1, 'stack_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest(),
                  'base_ack_commit': stack['base_ack_commit'],
                  'patches': [dict(item, outcome='applied') for item in stack['patches']]}
        provider_artifact(self.candidate)
        add_requirement(marker, stack)
        self.write_file('build/k618/ws/common/.hmos-native-stack.json', json.dumps(marker))
        # This fixture has an Image header only: tests never launch or emulate it.
        image = bytearray(64)
        image[56:60] = b'ARM\x64'
        self.write_file('build/k618/out-gki/arch/arm64/boot/Image', bytes(image))
        required = {'ARM64', 'OF', 'ARM_PSCI_FW', 'BLK_DEV_INITRD', 'BINFMT_ELF',
                    'PROC_FS', 'SYSFS', 'TMPFS', 'SERIAL_AMBA_PL011',
                    'SERIAL_AMBA_PL011_CONSOLE', 'SECURITY_SELINUX',
                    'SECURITY_SELINUX_DEVELOP'} | set(stack['config'])
        config = ''.join('CONFIG_' + key + '=y\n' for key in sorted(required))
        config += 'CONFIG_ANDROID_BINDER_DEVICES="binder,hwbinder,vndbinder"\n'
        config += ''.join('# CONFIG_' + key + ' is not set\n'
                          for key in stack.get('config_disable', []))
        self.write_file('build/k618/out-gki/.config', config)
        for header in ('linux/access_tokenid.h', 'linux/android/binder.h', 'linux/magic.h'):
            self.write_file('exported-uapi/include/' + header, 'fixture header; never compiled\n')
        self.checksums()

    def mutate_json(self, name, **changes):
        path = self.candidate / name
        value = json.loads(path.read_text())
        value.update(changes)
        path.write_text(json.dumps(value))
        self.checksums()

    def test_workflow_is_manual_read_only_bounded_and_retains_failure_evidence(self):
        text = WORKFLOW.read_text()
        self.assertIn('workflow_dispatch:', text)
        self.assertNotIn('workflow_run:', text)
        self.assertNotIn('pull_request', text)
        self.assertIn('actions: read', text)
        self.assertNotIn('write-all', text)
        self.assertIn('timeout-minutes: 20', text)
        self.assertIn('timeout-minutes: 5', text)
        self.assertIn('--qemu qemu-system-aarch64 --timeout 180', text)
        self.assertIn('qemu-system-arm gcc-aarch64-linux-gnu libc6-dev-arm64-cross', text)
        self.assertIn('if: always()\n        uses: actions/upload-artifact@v4', text)
        self.assertIn('include-hidden-files: true', text)
        self.assertIn('set -euo pipefail', text)
        self.assertEqual(text.count('--disposable-test-kernel'), 2)
        self.assertNotIn('scripts/config', text)
        self.assertNotIn('olddefconfig', text)
        self.assertNotIn('sudo python', text)
        self.assertNotIn('continue-on-error', text)

    def test_runner_directories_are_selected_by_a_step_before_use(self):
        text = WORKFLOW.read_text()
        # GitHub rejected runner.temp in job-level env before starting any job.
        job_env = text.split('    env:\n', 1)[1].split('    steps:\n', 1)[0]
        self.assertNotIn('runner.', job_env)
        self.assertNotIn('CANDIDATE_DIR:', job_env)
        self.assertNotIn('VM_EVIDENCE:', job_env)
        self.assertLess(text.index('name: Select disposable VM directories'),
                        text.index('name: Resolve successful same-repository source run'))
        runner_temp = self.root / 'runner temp'
        env_file = self.root / 'github env'
        environment = dict(os.environ, RUNNER_TEMP=str(runner_temp), GITHUB_ENV=str(env_file))
        subprocess.run(['sh', '-eu', '-c', script('vm-directory-selection')],
                       env=environment, check=True, capture_output=True, timeout=5)
        self.assertEqual(env_file.read_text().splitlines(), [
            'CANDIDATE_DIR=' + str(runner_temp / 'native-vm-candidate'),
            'VM_EVIDENCE=' + str(runner_temp / 'native-vm-evidence'),
        ])
        self.assertFalse(runner_temp.exists())

    def test_accepts_only_selected_successful_same_repository_source_artifact(self):
        self.select()
        selected = json.loads((self.evidence / 'selection.json').read_text())
        self.assertEqual(selected['artifact_id'], 789)
        self.assertEqual(selected['source_sha'], self.source_sha)
        self.assertEqual(selected['run_id'], self.run_id)
        self.assertIn('artifact_name=' + self.artifact['name'], (self.root / 'outputs').read_text())

    def test_rejects_foreign_failed_nonmanual_wrong_workflow_and_wrong_source_runs(self):
        for key, bad in [
            ('id', 123), ('repository', {'full_name': 'foreign/repo'}),
            ('head_repository', {'full_name': 'foreign/repo'}),
            ('path', '.github/workflows/other.yml'), ('event', 'pull_request'),
            ('status', 'in_progress'), ('conclusion', 'failure'), ('head_sha', 'bad'),
        ]:
            with self.subTest(key=key):
                original = self.source[key]
                self.source[key] = bad
                with self.assertRaises(ValueError):
                    self.select()
                self.source[key] = original

    def test_rejects_missing_duplicate_expired_and_misattributed_artifacts(self):
        for artifacts in ([], [self.artifact, self.artifact],
                          [dict(self.artifact, expired=True)],
                          [dict(self.artifact, name='baseline-gate4-999-not-a-rom')],
                          [dict(self.artifact, workflow_run={'id': 999, 'head_sha': self.source_sha})],
                          [dict(self.artifact, workflow_run={'id': int(self.run_id), 'head_sha': 'c' * 40})]):
            with self.subTest(artifacts=artifacts), self.assertRaises(ValueError):
                self.select(artifacts)

    def test_rejects_invalid_input_id_before_selection(self):
        for value in ('../123', '123\nabc', '0', '1; echo bad', '1' * 21):
            with self.subTest(value=value), patch.dict(self.environment, SOURCE_RUN_ID=value):
                with self.assertRaises(ValueError):
                    self.select()

    def test_verifies_current_stack_and_all_hashes_without_changing_image_or_config(self):
        self.candidate_fixture()
        before = {name: (self.candidate / name).read_bytes() for name in
                  ('build/k618/out-gki/arch/arm64/boot/Image', 'build/k618/out-gki/.config')}
        self.execute('candidate-verifier')
        result = json.loads((self.evidence / 'source-validation.json').read_text())
        self.assertEqual(result['status'], 'source-validated-not-run')
        self.assertEqual(result['source_sha'], self.source_sha)
        for claim in ('kernel_config_modified', 'native_runtime_test_passed',
                      'physical_tapas_tested', 'harmonyos7_abi_verified', 'selinux_enforcement_tested'):
            self.assertIs(result[claim], False)
        for name, data in before.items():
            self.assertEqual((self.candidate / name).read_bytes(), data)

    def test_rejects_non_native_and_mismatched_run_scope_metadata_even_with_valid_hashes(self):
        self.candidate_fixture()
        path = 'run-scope.json'
        original = (self.candidate / path).read_bytes()
        for key, bad in [('native_abi_candidate', False), ('commit', 'c' * 40),
                         ('run_id', '999'), ('repository', 'foreign/repo'),
                         ('scope', 'full'), ('workflow', 'foreign.yml')]:
            with self.subTest(key=key):
                self.mutate_json(path, **{key: bad})
                with self.assertRaisesRegex(ValueError, 'native candidate/run ID'):
                    self.execute('candidate-verifier')
                (self.candidate / path).write_bytes(original)
                self.checksums()

    def test_rejects_older_or_mismatched_stack_receipt_even_with_valid_hashes(self):
        self.candidate_fixture()
        self.mutate_json('build/k618/ws/common/.hmos-native-stack.json', stack_sha256='c' * 64)
        with self.assertRaisesRegex(ValueError, 'reviewed current stack'):
            self.execute('candidate-verifier')

    def test_rejects_tampered_missing_and_unindexed_files(self):
        self.candidate_fixture()
        path = self.candidate / 'exported-uapi/include/linux/access_tokenid.h'
        original = path.read_bytes()
        path.write_text('modified')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.execute('candidate-verifier')
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'exactly every'):
            self.execute('candidate-verifier')
        path.write_bytes(original)
        self.write_file('unexpected-file', 'not indexed')
        with self.assertRaisesRegex(ValueError, 'exactly every'):
            self.execute('candidate-verifier')

    def test_rejects_unsafe_duplicate_checksum_records_and_symlinks(self):
        self.candidate_fixture()
        sums = self.candidate / 'SHA256SUMS'
        original = sums.read_text()
        for name in ('../outside', '/absolute', './run-scope.json', 'build//Image',
                     'build/../Image', 'build\\Image', 'SHA256SUMS'):
            sums.write_text(original + 'c' * 64 + '  ' + name + '\n')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Unsafe or duplicate'):
                self.execute('candidate-verifier')
        sums.write_text(original + original.splitlines()[0] + '\n')
        with self.assertRaisesRegex(ValueError, 'Unsafe or duplicate'):
            self.execute('candidate-verifier')
        sums.write_text(original)
        (self.candidate / 'outside-link').symlink_to(self.root / 'outside')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.execute('candidate-verifier')


if __name__ == '__main__':
    unittest.main()
