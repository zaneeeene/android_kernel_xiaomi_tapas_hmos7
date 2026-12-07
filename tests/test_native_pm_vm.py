# SPDX-License-Identifier: MIT
"""Host admission, archive, protocol and supervision tests; no guest power path.

ELF/header/console fixtures exercise launcher validation only. Their synthetic
passes never serve as kernel/HDF runtime evidence. Actual C init execution here
is deliberately refused before mounts; parser harnesses call only pure helpers.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pdr_fixture import provider_artifact, add_requirement

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('native_pm_vm', ROOT / 'tools/native_pm_vm.py')
pm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pm)
vm = pm.vm


def elf():
    data = bytearray(120)
    data[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HH', data, 16, 2, 183)
    struct.pack_into('<Q', data, 32, 64)
    struct.pack_into('<HH', data, 54, 56, 1)
    struct.pack_into('<I', data, 64, 1)
    return bytes(data)


def cpio_members(data):
    """Independent public-newc decoder, also detects trailing member composition."""
    entries, offset = {}, 0
    while True:
        if data[offset:offset + 6] != b'070701':
            raise AssertionError('bad archive')
        values = [int(data[offset + 6 + i * 8:offset + 14 + i * 8], 16) for i in range(13)]
        offset += 110
        name = data[offset:offset + values[11] - 1].decode()
        offset = (offset + values[11] + 3) & ~3
        payload = data[offset:offset + values[6]]
        offset = (offset + values[6] + 3) & ~3
        if name == 'TRAILER!!!':
            return entries
        if name in entries:
            raise AssertionError('duplicate archive member')
        entries[name] = (values[1], values[2], values[3], values[4], payload)


def basic_log(nonce):
    return ('\n'.join([
        vm.PREFIX + f'START nonce={nonce} machine=aarch64 policy=permissive-vm-only',
        vm.SELFTEST_PASS, vm.SELFTEST_ABI_PASS,
        vm.PREFIX + f'TOKEN_CHILD_PASS nonce={nonce} child_exit=0', vm.HDF_SELFTEST_PASS,
        vm.PREFIX + f'HDF_CHILD_PASS nonce={nonce} child_exit=0',
        vm.PREFIX + f'PASS nonce={nonce} child_exit=0 machine=aarch64 policy=permissive-vm-only',
        vm.PREFIX + f'POWEROFF nonce={nonce}', '[ 1.0] reboot: Power down']) + '\n').encode()


def pm_lines(nonce):
    return [pm.PREFIX + f'START nonce={nonce} machine=aarch64 policy=permissive-vm-only',
            pm.SELFTEST_PASS, pm.PREFIX + f'PM_CHILD_PASS nonce={nonce} child_exit=0',
            pm.PREFIX + f'PASS nonce={nonce} child_exit=0 machine=aarch64 policy=permissive-vm-only',
            pm.PREFIX + f'POWEROFF nonce={nonce}', '[ 2.0] reboot: Power down']


class NativePmVmTests(unittest.TestCase):
    nonce = 'b' * 32

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='hdf-pm-launcher-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.basic_bundle = self.root / 'basic-bundle'
        self.basic_run = self.root / 'basic-run'
        self.commands = []

    def compiler_fixture(self, command, **kwargs):
        self.commands.append(command)
        if command[-1] == '--version':
            return subprocess.CompletedProcess(command, 0, b'host-test compiler fixture\n')
        self.assertIn('-static', command)
        self.assertIn('-no-pie', command)
        Path(command[command.index('-o') + 1]).write_bytes(elf())
        return subprocess.CompletedProcess(command, 0)

    def make_basic(self):
        record = json.loads((vm.STACK / 'series.json').read_text())
        self.config = self.root / '.config'
        symbols = sorted(set(vm.REQUIRED_CONFIG) | set(pm.REQUIRED_PM_CONFIG) | set(record['config']))
        disabled = sorted(set(record.get('config_disable', [])) | set(pm.DISABLED_PM_CONFIG))
        self.config.write_text(''.join('CONFIG_' + key + '=y\n' for key in symbols)
            + 'CONFIG_ANDROID_BINDER_DEVICES="binder,hwbinder,vndbinder"\n'
            + ''.join('# CONFIG_' + key + ' is not set\n' for key in disabled))
        self.stack_receipt = self.root / '.hmos-native-stack.json'
        self.stack_receipt.write_text(json.dumps(add_requirement({'schema': 1,
            'stack_sha256': vm.digest(vm.STACK / 'series.json'),
            'base_ack_commit': record['base_ack_commit'],
            'patches': [dict(entry, outcome='applied') for entry in record['patches']]}, record)))
        self.image = self.root / 'Image'
        image = bytearray(64); image[56:60] = b'ARM\x64'; self.image.write_bytes(image)
        uapi = self.root / 'uapi'
        for name in ('linux/access_tokenid.h', 'linux/android/binder.h', 'linux/magic.h'):
            path = uapi / name; path.parent.mkdir(exist_ok=True, parents=True); path.write_text('header fixture\n')
        providers = provider_artifact(self.root / 'provider-candidate')
        with patch.object(vm, 'tool_path', return_value='/host-test/cross-gcc'), \
                patch.object(vm.subprocess, 'run', side_effect=self.compiler_fixture), \
                patch.object(vm.secrets, 'token_hex', return_value=self.nonce):
            receipt = vm.prepare(self.image, self.config, self.stack_receipt, uapi,
                                 self.basic_bundle, disposable=True, provider_evidence_root=providers)
        self.basic_run.mkdir()
        (self.basic_run / 'console.log').write_bytes(basic_log(receipt['nonce']))
        result = {'schema': 1, 'scope': vm.SCOPE, 'status': 'passed',
                  **vm.analyze_result(basic_log(receipt['nonce']), receipt['nonce'], 0),
                  'nonce': receipt['nonce'],
                  'prepare_receipt_sha256': vm.digest(self.basic_bundle / 'prepare.json'),
                  'artifact_sha256': receipt['files'],
                  'provider_source_evidence': receipt['provider_source_evidence'],
                  'console_log_sha256': vm.digest(self.basic_run / 'console.log'),
                  'console_log_bytes': (self.basic_run / 'console.log').stat().st_size}
        result.update({key: False for key in ('kernel_config_modified', 'physical_tapas_tested',
            'drivers_verified', 'harmonyos7_abi_verified', 'harmonyos7_boot_verified',
            'selinux_enforcement_tested', 'hdf_queued_system_events_tested',
            'hdf_pm_completion_tested', 'binder_cross_process_identity_verified')})
        (self.basic_run / 'result.json').write_text(json.dumps(result))
        return receipt

    def make_pm(self):
        self.make_basic()
        self.bundle = self.root / 'pm-bundle'
        with patch.object(vm, 'tool_path', return_value='/host-test/cross-gcc'), \
                patch.object(pm.subprocess, 'run', side_effect=self.compiler_fixture), \
                patch.object(pm.secrets, 'token_hex', return_value='c' * 32), \
                patch.object(pm.subprocess, 'Popen') as launch:
            receipt = pm.prepare(self.image, self.config, self.stack_receipt,
                                 self.basic_bundle, self.basic_run, self.bundle, disposable=True)
        launch.assert_not_called()
        return receipt

    def test_pm_config_requires_actual_builtin_freezer_debug_and_no_autosleep(self):
        self.make_basic()
        original = self.config.read_text()
        self.assertFalse(pm.verify_pm_config(self.config)['kernel_config_modified'])
        for symbol in pm.REQUIRED_PM_CONFIG:
            for bad in ('CONFIG_' + symbol + '=m', '# CONFIG_' + symbol + ' is not set', ''):
                self.config.write_text(original.replace('CONFIG_' + symbol + '=y', bad))
                with self.subTest(symbol=symbol, bad=bad), self.assertRaisesRegex(ValueError, 'kernel config is not changed'):
                    pm.verify_pm_config(self.config)
        for symbol in pm.DISABLED_PM_CONFIG:
            self.config.write_text(original.replace('# CONFIG_' + symbol + ' is not set', 'CONFIG_' + symbol + '=y'))
            with self.assertRaises(ValueError):
                pm.verify_pm_config(self.config)
        self.config.write_text(original + 'CONFIG_PM_DEBUG=y\n')
        with self.assertRaises(ValueError):
            pm.verify_pm_config(self.config)

    def test_basic_gate_reparses_console_and_matches_artifacts_not_only_boolean(self):
        self.make_basic()
        good = pm.verify_basic_gate(self.basic_bundle, self.basic_run)
        self.assertTrue(good['console_reparsed_pass'])
        self.assertFalse(good['external_build_authentication_performed'])
        result_path = self.basic_run / 'result.json'
        original = result_path.read_text()
        for key, bad in [('status', 'failed'), ('nonce', 'a' * 32), ('prepare_receipt_sha256', '0' * 64),
                         ('artifact_sha256', {}), ('console_log_sha256', '0' * 64),
                         ('qemu_returncode', True), ('timed_out', True), ('physical_tapas_tested', True)]:
            value = json.loads(original); value[key] = bad; result_path.write_text(json.dumps(value))
            with self.subTest(key=key), self.assertRaises(ValueError):
                pm.verify_basic_gate(self.basic_bundle, self.basic_run)
        result_path.write_text(original)
        # Update every checksum/boolean after deleting a real child marker: reparsing must still refuse.
        console = self.basic_run / 'console.log'
        console.write_bytes(basic_log(self.nonce).replace((vm.PREFIX + f'HDF_CHILD_PASS nonce={self.nonce} child_exit=0\n').encode(), b''))
        value = json.loads(original); value['console_log_sha256'] = vm.digest(console)
        value['console_log_bytes'] = console.stat().st_size; result_path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'independently prove'):
            pm.verify_basic_gate(self.basic_bundle, self.basic_run)

    def test_basic_gate_verifies_exact_basic_initramfs_and_current_guest_source(self):
        self.make_basic()
        archive = self.basic_bundle / 'initramfs.cpio'
        archive.write_bytes(archive.read_bytes() + b'extra data')
        prepare = self.basic_bundle / 'prepare.json'; record = json.loads(prepare.read_text())
        record['files']['initramfs.cpio'] = vm.digest(archive); prepare.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, 'initramfs differs'):
            pm.verify_basic_gate(self.basic_bundle, self.basic_run)

    def test_prepare_separate_two_executable_guest_and_rechecks_input_identity(self):
        prepared = self.make_pm()
        self.assertEqual(prepared['status'], 'prepared-not-run')
        self.assertNotEqual(prepared['nonce'], self.nonce)
        self.assertFalse(prepared['hdf_pm_freezer_cycle_test_passed'])
        entries = cpio_members((self.bundle / 'initramfs.cpio').read_bytes())
        self.assertEqual(set(entries), {'dev', 'proc', 'sys', 'tmp', 'dev/console', 'dev/null',
                                        'hmos-vm-only', 'init', 'hdf-pm-selftest'})
        self.assertEqual(entries['hmos-vm-only'][4], (prepared['nonce'] + '\n').encode())
        self.assertTrue(all(entry[1:3] == (0, 0) for entry in entries.values()))
        self.assertEqual(entries['hmos-vm-only'][0], stat.S_IFREG | 0o400)
        self.assertEqual(pm.verify_bundle(self.bundle, self.basic_bundle, self.basic_run)['files'], prepared['files'])
        self.assertEqual((self.bundle / 'Image').read_bytes(), self.image.read_bytes())
        self.assertEqual((self.bundle / '.config').read_bytes(), self.config.read_bytes())
        self.assertTrue(all('-DHMOS_VM_NONCE="' + prepared['nonce'] + '"' in command
                            for command in prepared['compile_commands']))

    def test_identical_kernel_is_required_before_output_or_compile(self):
        self.make_basic()
        altered = self.root / 'other-Image'
        altered.write_bytes(self.image.read_bytes() + b'different bytes')
        output = self.root / 'must-remain-absent'
        with patch.object(pm.subprocess, 'run') as compiler, self.assertRaisesRegex(ValueError, 'identical Image'):
            pm.prepare(altered, self.config, self.stack_receipt, self.basic_bundle, self.basic_run, output, disposable=True)
        compiler.assert_not_called()
        self.assertFalse(output.exists())

    def test_reused_basic_nonce_refuses_before_output_or_guest_compile(self):
        self.make_basic()
        output = self.root / 'must-remain-absent'
        with patch.object(vm, 'tool_path', return_value='/host-test/cross-gcc'), \
                patch.object(pm.secrets, 'token_hex', return_value=self.nonce), \
                patch.object(pm.subprocess, 'run') as compile_guest, self.assertRaisesRegex(ValueError, 'fresh nonce'):
            pm.prepare(self.image, self.config, self.stack_receipt, self.basic_bundle, self.basic_run, output, disposable=True)
        compile_guest.assert_not_called()
        self.assertFalse(output.exists())

    def test_missing_acknowledgement_and_short_timeout_refuse_before_any_launch(self):
        with patch.object(pm.subprocess, 'Popen') as launch, patch.object(pm.subprocess, 'run') as compile_guest:
            with self.assertRaisesRegex(ValueError, 'disposable'):
                pm.prepare('/missing', '/missing', '/missing', '/missing', '/missing', '/missing')
            with self.assertRaisesRegex(ValueError, 'disposable'):
                pm.run('/missing', '/missing', '/missing', '/missing')
            for timeout in (0, 69, 89, 601, True):
                with self.assertRaisesRegex(ValueError, '90 and 600'):
                    pm.run('/missing', '/missing', '/missing', '/missing', timeout=timeout, disposable=True)
        launch.assert_not_called(); compile_guest.assert_not_called()

    def test_pm_archive_and_prerequisite_mutations_fail_before_launch(self):
        prepared = self.make_pm()
        archive = self.bundle / 'initramfs.cpio'
        original = archive.read_bytes()
        archive.write_bytes(original + b'addition')
        receipt = self.bundle / 'prepare.json'; record = json.loads(receipt.read_text())
        record['files']['initramfs.cpio'] = vm.digest(archive); receipt.write_text(json.dumps(record))
        with patch.object(pm.subprocess, 'Popen') as launch, self.assertRaisesRegex(ValueError, 'exact verified guest composition'):
            pm.run(self.bundle, self.basic_bundle, self.basic_run, self.root / 'never-run', disposable=True)
        launch.assert_not_called()
        archive.write_bytes(original); receipt.write_text(json.dumps(prepared))
        record = dict(prepared); record['hdf_pm_freezer_cycle_test_passed'] = True
        receipt.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, 'cannot claim runtime'):
            pm.verify_bundle(self.bundle, self.basic_bundle, self.basic_run)
        receipt.write_text(json.dumps(prepared))
        basic_result = self.basic_run / 'result.json'; record = json.loads(basic_result.read_text())
        record['unexpected-new-field'] = 'post-prepare mutation'; basic_result.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, 'prerequisite basic VM evidence changed'):
            pm.verify_bundle(self.bundle, self.basic_bundle, self.basic_run)

    def test_qemu_command_uses_separate_nonce_no_disk_or_network_and_zero_pm_delay(self):
        command = pm.qemu_command('/usr/bin/qemu-system-aarch64', self.root / 'bundle', 'a' * 32)
        self.assertEqual(command[command.index('-nic') + 1], 'none')
        self.assertEqual(command[command.index('-accel') + 1], 'tcg')
        self.assertNotIn('-drive', command); self.assertNotIn('-hda', command)
        self.assertIn('hmos.hdf_pm_test=' + 'a' * 32, command[-1].split())
        self.assertIn('suspend.pm_test_delay=0', command[-1].split())

    def test_result_rejects_each_missing_duplicate_wrong_nonce_or_unordered_marker(self):
        good = pm_lines(self.nonce)
        def analyze(lines):
            return pm.analyze_result(('\r\n'.join(lines) + '\r\n').encode(), self.nonce, 0)
        self.assertTrue(analyze(good)['hdf_pm_freezer_cycle_test_passed'])
        for i in range(len(good)):
            lines = good.copy(); lines.pop(i)
            self.assertFalse(analyze(lines)['hdf_pm_freezer_cycle_test_passed'])
            if i < 5:
                lines = good.copy(); lines.insert(i, good[i])
                self.assertFalse(analyze(lines)['hdf_pm_freezer_cycle_test_passed'])
        for i in (0, 2, 3, 4):
            lines = good.copy(); lines[i] = lines[i].replace(self.nonce, 'a' * 32)
            self.assertFalse(analyze(lines)['hdf_pm_freezer_cycle_test_passed'])
        for i in range(len(good) - 1):
            lines = good.copy(); lines[i], lines[i+1] = lines[i+1], lines[i]
            self.assertFalse(analyze(lines)['hdf_pm_freezer_cycle_test_passed'])
        lines = good.copy(); lines[1] = vm.HDF_SELFTEST_PASS
        self.assertFalse(analyze(lines)['hdf_pm_freezer_cycle_test_passed'])

    def test_failures_override_complete_markers_and_limits_remain_false(self):
        good = ('\n'.join(pm_lines(self.nonce)) + '\n').encode()
        for diagnostic in (b'Kernel panic', b'Oops:', b'BUG:', b'Unable to handle kernel',
                           b'FAIL HDF PM: writer not reaped', b'Refusing:', b'HdfKeventWait: timeout', b'\xff'):
            self.assertFalse(pm.analyze_result(good + diagnostic, self.nonce, 0)['hdf_pm_freezer_cycle_test_passed'])
        for kwargs in ({'timed_out':True}, {'log_limit':True}):
            self.assertFalse(pm.analyze_result(good, self.nonce, 0, **kwargs)['hdf_pm_freezer_cycle_test_passed'])
        result = pm.analyze_result(good, self.nonce, 0)
        for claim in pm.UNVERIFIED:
            self.assertIs(result[claim], False)

    def test_run_supervises_actual_process_result_and_timeout_overrides_complete_markers(self):
        prepared = self.make_pm()
        parent = self
        class Process:
            pid = 424242
            def __init__(self, live): self.live = live
            def poll(self): return None if self.live else 0
            def wait(self): return -9 if self.live else 0
        def launch(live):
            def popen(command, **kwargs):
                parent.assertTrue(kwargs['start_new_session'])
                kwargs['stdout'].write(('\n'.join(pm_lines(prepared['nonce'])) + '\n').encode())
                return Process(live)
            return popen
        with patch.object(vm, 'tool_path', return_value='/host-test/qemu'), \
                patch.object(pm.subprocess, 'Popen', side_effect=launch(False)):
            passed = pm.run(self.bundle, self.basic_bundle, self.basic_run, self.root / 'run-fixture', disposable=True)
        self.assertEqual(passed['status'], 'passed')
        self.assertFalse(passed['device_or_platform_suspend_tested'])
        with patch.object(vm, 'tool_path', return_value='/host-test/qemu'), \
                patch.object(pm.subprocess, 'Popen', side_effect=launch(True)), \
                patch.object(pm.time, 'monotonic', side_effect=[0, 100, 101]), \
                patch.object(pm.os, 'killpg') as kill:
            failed = pm.run(self.bundle, self.basic_bundle, self.basic_run, self.root / 'timeout-fixture', timeout=90, disposable=True)
        self.assertEqual(failed['status'], 'failed')
        self.assertIn('qemu-timeout', failed['failures'])
        kill.assert_called_with(424242, pm.signal.SIGKILL)


class PmInitTests(unittest.TestCase):
    def test_actual_init_strict_compile_refuses_host_and_pure_parsers_reject_conflicts(self):
        compiler = shlex.split(os.environ.get('CC', 'cc'))
        if not compiler or not shutil.which(compiler[0]):
            self.skipTest('Host compiler unavailable; init guard compile unverified')
        with tempfile.TemporaryDirectory(prefix='hdf-pm-init-') as tmp:
            tree = Path(tmp)
            flags = compiler + ['-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
                                '-DHMOS_VM_NONCE="0123456789abcdef0123456789abcdef"']
            executable = tree / 'init-refuses-host'
            subprocess.run(flags + [str(pm.VM_INIT), '-o', str(executable)], check=True, capture_output=True, timeout=60)
            result = subprocess.run([str(executable)], capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertTrue(result.stderr.startswith(b'Refusing:'))
            harness = tree / 'parsers.c'
            harness.write_text(r'''
#define main uncalled_pm_init
#include "hdf-pm-init.c"
#undef main
#include <assert.h>
static bool args(const char *input) {
    char line[1024]; assert(strlen(input) < sizeof(line)); strcpy(line,input);
    return bootargs_valid(line, HMOS_VM_NONCE);
}
int main(void) {
    const char *good="hmos.disposable_vm=1 hmos.hdf_pm_test=0123456789abcdef0123456789abcdef suspend.pm_test_delay=0";
    assert(args(good));
    char value[1024];
    const char *bad[]={"hmos.disposable_vm=1", "hmos.disposable_vm=0", "hmos.hdf_pm_test=wrong", "suspend.pm_test_delay=5", "suspend.pm_test_delay=0"};
    for (size_t i=0;i<sizeof(bad)/sizeof(bad[0]);i++) {
        snprintf(value,sizeof(value),"%s %s",good,bad[i]); assert(!args(value));
    }
    assert(!args("hmos.disposable_vm=1 suspend.pm_test_delay=0"));
    const unsigned char compatible[]="vendor,first\0linux,dummy-virt\0";
    assert(compatible_valid(compatible,sizeof(compatible)-1));
    assert(!compatible_valid(compatible,sizeof(compatible)-2));
    assert(!compatible_valid((const unsigned char *)"linux,dummy-virt-x\0",19));
    return 0;
}
''')
            binary = tree / 'parsers'
            subprocess.run(flags + ['-I', str(pm.VM_INIT.parent), str(harness), '-o', str(binary)], check=True, capture_output=True, timeout=60)
            subprocess.run([str(binary)], check=True, capture_output=True, timeout=5)


class PmWorkflowTests(unittest.TestCase):
    def test_pm_steps_are_opt_in_after_basic_success_with_same_candidate_and_prerequisite(self):
        workflow = (ROOT / '.github/workflows/native-vm.yml').read_text()
        self.assertIn('pm_cycle:', workflow)
        block = workflow.split('      pm_cycle:', 1)[1].split('permissions:', 1)[0]
        self.assertIn('type: boolean', block); self.assertIn('default: false', block)
        basic = workflow.index('      - name: Run permissive disposable QEMU native-interface test')
        pm_prepare = workflow.index('      - name: Prepare opt-in real HDF PM freezer guest')
        pm_run = workflow.index('      - name: Run opt-in real HDF PM freezer cycle')
        self.assertLess(basic, pm_prepare); self.assertLess(pm_prepare, pm_run)
        for section in (workflow[pm_prepare:pm_run], workflow[pm_run:workflow.index('      - name: Record narrow evidence boundary')]):
            self.assertIn('if: ${{ success() && inputs.pm_cycle }}', section)
            self.assertIn('--basic-bundle "$VM_EVIDENCE/bundle"', section)
            self.assertIn('--basic-run "$VM_EVIDENCE/run"', section)
            self.assertIn('--disposable-pm-freezer-test', section)
        prepare = workflow[pm_prepare:pm_run]
        self.assertIn('$CANDIDATE_DIR/build/k618/out-gki/arch/arm64/boot/Image', prepare)
        self.assertIn('$CANDIDATE_DIR/build/k618/out-gki/.config', prepare)
        self.assertNotIn('scripts/config', prepare)
        if shutil.which('bash'):
            for section in (workflow[pm_prepare:pm_run], workflow[pm_run:workflow.index('      - name: Record narrow evidence boundary')]):
                script = section.split('        run: |\n', 1)[1]
                script = '\n'.join(line[10:] for line in script.splitlines()) + '\n'
                subprocess.run(['bash', '-n'], input=script.encode(), check=True, capture_output=True, timeout=5)


if __name__ == '__main__':
    unittest.main()
