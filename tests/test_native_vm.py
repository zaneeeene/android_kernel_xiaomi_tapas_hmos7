# SPDX-License-Identifier: MIT
import importlib.util
import json
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest.mock import patch
from pdr_fixture import provider_artifact, add_requirement

spec = importlib.util.spec_from_file_location('native_vm', Path(__file__).resolve().parents[1] / 'tools/native_vm.py')
vm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vm)


def decode_newc(data):
    """Independent reader of the public newc header layout for archive assertions."""
    result = {}
    offset = 0
    while True:
        if data[offset:offset + 6] != b'070701':
            raise AssertionError('Not a newc archive')
        fields = [int(data[offset + 6 + i * 8:offset + 14 + i * 8], 16) for i in range(13)]
        offset += 110
        name = data[offset:offset + fields[11] - 1].decode('ascii')
        offset = (offset + fields[11] + 3) & ~3
        payload = data[offset:offset + fields[6]]
        offset = (offset + fields[6] + 3) & ~3
        if name == 'TRAILER!!!':
            return result
        result[name] = {'mode': fields[1], 'uid': fields[2], 'gid': fields[3],
                        'mtime': fields[5], 'major': fields[9], 'minor': fields[10],
                        'payload': payload}


def elf(machine=183, kind=1):
    data = bytearray(120)
    data[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HH', data, 16, 2, machine)
    struct.pack_into('<Q', data, 32, 64)
    struct.pack_into('<HH', data, 54, 56, 1)
    struct.pack_into('<I', data, 64, kind)
    return bytes(data)


class NativeVmTests(unittest.TestCase):
    nonce = 'b' * 32

    def config_and_receipt(self, root):
        manifest = vm.STACK / 'series.json'
        record = json.loads(manifest.read_text())
        config = root / '.config'
        symbols = sorted(set(vm.REQUIRED_CONFIG) | set(record['config']))
        config.write_text(''.join('CONFIG_' + key + '=y\n' for key in symbols)
                          + 'CONFIG_ANDROID_BINDER_DEVICES="binder,hwbinder,vndbinder"\n'
                          + ''.join('# CONFIG_' + key + ' is not set\n'
                                    for key in record.get('config_disable', [])))
        marker = root / '.hmos-native-stack.json'
        marker.write_text(json.dumps(add_requirement({'schema': 1, 'stack_sha256': vm.digest(manifest),
            'base_ack_commit': record['base_ack_commit'],
            'patches': [dict(item, outcome='applied') for item in record['patches']]}, record)))
        return config, marker

    def passing_log(self):
        return ('boot log\r\n' + vm.PREFIX + f'START nonce={self.nonce} machine=aarch64 policy=permissive-vm-only\r\n'
                + vm.SELFTEST_PASS + '\r\n'
                + vm.SELFTEST_ABI_PASS + '\r\n'
                + vm.PREFIX + f'TOKEN_CHILD_PASS nonce={self.nonce} child_exit=0\r\n'
                + vm.HDF_SELFTEST_PASS + '\r\n'
                + vm.PREFIX + f'HDF_CHILD_PASS nonce={self.nonce} child_exit=0\r\n'
                + vm.PREFIX + f'PASS nonce={self.nonce} child_exit=0 machine=aarch64 policy=permissive-vm-only\r\n'
                + vm.PREFIX + f'POWEROFF nonce={self.nonce}\r\n'
                + '[    0.92] reboot: Power down\r\n').encode()

    def test_newc_contains_root_owned_executables_and_console_without_host_mknod(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init = root / 'init'; init.write_bytes(b'init fixture')
            test = root / 'test'; test.write_bytes(b'test fixture')
            hdf = root / 'hdf'; hdf.write_bytes(b'hdf fixture')
            archive = vm.initramfs(init, test, hdf, self.nonce)
            entries = decode_newc(archive)
            self.assertEqual(len(archive) % 512, 0)
            self.assertEqual(set(entries), {'dev', 'proc', 'sys', 'tmp', 'dev/console',
                             'dev/null', 'hmos-vm-only', 'init', 'access-token-selftest',
                             'hdf-selftest'})
            self.assertEqual(entries['init']['payload'], b'init fixture')
            self.assertEqual(entries['access-token-selftest']['mode'], stat.S_IFREG | 0o755)
            self.assertEqual(entries['hdf-selftest']['payload'], b'hdf fixture')
            self.assertEqual(entries['hdf-selftest']['mode'], stat.S_IFREG | 0o755)
            self.assertEqual(entries['dev/console']['mode'], stat.S_IFCHR | 0o600)
            self.assertEqual((entries['dev/console']['major'], entries['dev/console']['minor']), (5, 1))
            self.assertEqual(entries['hmos-vm-only']['payload'], (self.nonce + '\n').encode())
            self.assertTrue(all((item['uid'], item['gid'], item['mtime']) == (0, 0, 0)
                                for item in entries.values()))
            self.assertEqual(archive, vm.initramfs(init, test, hdf, self.nonce))
            self.assertEqual(sorted(path.name for path in root.iterdir()), ['hdf', 'init', 'test'])

    def test_archive_rejects_path_escape_duplicate_and_symlink(self):
        for name in ('../init', '/init', 'dev/../init', 'dev//console', '.', 'TRAILER!!!'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                vm.pack_newc([{'name': name, 'mode': stat.S_IFREG | 0o755}])
        with self.assertRaises(ValueError):
            vm.pack_newc([{'name': 'init', 'mode': stat.S_IFREG}] * 2)
        with self.assertRaises(ValueError):
            vm.pack_newc([{'name': 'init', 'mode': stat.S_IFLNK, 'data': b'/host'}])

    def test_kernel_and_elf_architecture_and_static_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'artifact'
            path.write_bytes(elf())
            self.assertTrue(vm.static_aarch64(path)['static'])
            with self.assertRaises(ValueError):
                vm.kernel_image(path)
            for data in (elf(machine=62), elf(kind=3), elf(kind=2), elf()[:70]):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    vm.static_aarch64(path)
            data = bytearray(64); data[56:60] = b'ARM\x64'; path.write_bytes(data)
            self.assertEqual(vm.kernel_image(path)['machine'], 'aarch64')

    def test_requires_native_marker_builtin_console_and_named_binder(self):
        with tempfile.TemporaryDirectory() as tmp:
            config, marker = self.config_and_receipt(Path(tmp))
            before = config.read_bytes()
            self.assertFalse(vm.verify_native(config, marker)['kernel_config_modified'])
            self.assertEqual(config.read_bytes(), before)
            for original, replacement in [
                ('CONFIG_SERIAL_AMBA_PL011=y', 'CONFIG_SERIAL_AMBA_PL011=m'),
                ('CONFIG_ACCESS_TOKENID=y', '# CONFIG_ACCESS_TOKENID is not set'),
                ('CONFIG_DRIVERS_HDF=y', '# CONFIG_DRIVERS_HDF is not set'),
                ('# CONFIG_HDF_KEVENT_FB is not set', 'CONFIG_HDF_KEVENT_FB=y'),
                ('"binder,hwbinder,vndbinder"', '"hwbinder,vndbinder"'),
            ]:
                config.write_text(before.decode().replace(original, replacement))
                with self.assertRaises(ValueError):
                    vm.verify_native(config, marker)
            config.write_bytes(before)
            record = json.loads(marker.read_text()); record['stack_sha256'] = '0' * 64
            marker.write_text(json.dumps(record))
            with self.assertRaises(ValueError):
                vm.verify_native(config, marker)

    def test_binder_backend_is_selected_from_unchanged_kernel_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            config, marker = self.config_and_receipt(Path(tmp))
            original = config.read_text()
            for setting, expected in [('# CONFIG_ANDROID_BINDERFS is not set', 'misc'),
                                      ('CONFIG_ANDROID_BINDERFS=y', 'binderfs')]:
                config.write_text(original + setting + '\n')
                before = config.read_bytes()
                self.assertEqual(vm.verify_native(config, marker)['binder_device_backend'], expected)
                self.assertEqual(config.read_bytes(), before)

    def test_output_never_overwrites_existing_files_or_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); existing = root / 'existing'; existing.mkdir()
            (existing / 'keep').write_text('keep')
            with self.assertRaises(ValueError):
                vm.new_output(existing)
            link = root / 'link'; link.symlink_to(root / 'missing')
            with self.assertRaises(ValueError):
                vm.new_output(link)
            self.assertEqual((existing / 'keep').read_text(), 'keep')

    def test_disposable_acknowledgment_precedes_any_build_or_run(self):
        with patch.object(vm.subprocess, 'Popen') as process:
            with self.assertRaisesRegex(ValueError, 'disposable'):
                vm.run('/nonexistent', '/nonexistent')
            with self.assertRaisesRegex(ValueError, 'disposable'):
                vm.prepare('/a', '/b', '/c', '/d', '/e')
            process.assert_not_called()

    def test_preparation_never_runs_guest_and_run_rechecks_archive_composition(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); config, marker = self.config_and_receipt(root)
            config.write_text(config.read_text() + 'CONFIG_ANDROID_BINDERFS=y\n')
            image = root / 'Image'; data = bytearray(64); data[56:60] = b'ARM\x64'
            image.write_bytes(data)
            uapi = root / 'uapi'
            for name in ('linux/access_tokenid.h', 'linux/android/binder.h', 'linux/magic.h'):
                path = uapi / name; path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('unit header fixture\n')
            commands = []
            def compile_fixture(command, **kwargs):
                commands.append(command)
                if command[-1] == '--version':
                    return vm.subprocess.CompletedProcess(command, 0, b'fixture cross compiler\n')
                self.assertIn('-static', command)
                self.assertIn('-no-pie', command)
                Path(command[command.index('-o') + 1]).write_bytes(elf())
                return vm.subprocess.CompletedProcess(command, 0)
            bundle = root / 'bundle'
            providers = provider_artifact(root / 'provider-candidate')
            with patch.object(vm, 'tool_path', return_value='/fixture/cross-gcc'), \
                    patch.object(vm.subprocess, 'run', side_effect=compile_fixture), \
                    patch.object(vm.subprocess, 'Popen') as launch:
                result = vm.prepare(image, config, marker, uapi, bundle, disposable=True, provider_evidence_root=providers)
            launch.assert_not_called()
            self.assertEqual(len(commands), 4)
            self.assertEqual(result['status'], 'prepared-not-run')
            self.assertFalse(result['native_runtime_test_passed'])
            self.assertFalse(result['hdf_core_test_passed'])
            self.assertEqual(set(result['guest_executables']),
                             {'init', 'access-token-selftest', 'hdf-selftest'})
            nonce_flag = '-DHMOS_VM_NONCE="' + result['nonce'] + '"'
            for executable in ('init', 'hdf-selftest'):
                command = next(item for item in commands if item[-1] == str(bundle / executable))
                self.assertIn(nonce_flag, command)
            init_command = next(item for item in commands if item[-1] == str(bundle / 'init'))
            self.assertIn('-DHMOS_VM_BINDERFS=1', init_command)
            self.assertEqual(init_command[init_command.index('-I') + 1], str(uapi))
            self.assertEqual(result['native_stack']['binder_device_backend'], 'binderfs')
            self.assertEqual((bundle / 'hdf-selftest.c').read_bytes(), vm.HDF_SELFTEST.read_bytes())
            self.assertEqual(vm.verify_bundle(bundle)['files'], result['files'])
            # Old bundles cannot silently skip the HDF executable or its source.
            receipt_path = bundle / 'prepare.json'
            original_receipt = receipt_path.read_bytes()
            receipt = json.loads(original_receipt)
            receipt['native_stack']['binder_device_backend'] = 'misc'
            receipt_path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, 'selected native configuration'):
                vm.verify_bundle(bundle)
            receipt_path.write_bytes(original_receipt)
            receipt = json.loads(original_receipt)
            receipt['files'].pop('hdf-selftest')
            receipt_path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                vm.verify_bundle(bundle)
            receipt_path.write_bytes(original_receipt)
            # Rehashing an incompatible HDF ELF still fails architecture admission.
            hdf = bundle / 'hdf-selftest'
            original_hdf = hdf.read_bytes()
            hdf.write_bytes(elf(machine=62))
            receipt = json.loads(original_receipt)
            receipt['files']['hdf-selftest'] = vm.digest(hdf)
            receipt_path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, 'AArch64'):
                vm.verify_bundle(bundle)
            hdf.write_bytes(original_hdf)
            receipt_path.write_bytes(original_receipt)
            # Even a rewritten hash does not make a different archive match the
            # exact hashed executables and per-preparation marker.
            archive = bundle / 'initramfs.cpio'; archive.write_bytes(b'not the generated initramfs')
            receipt = json.loads((bundle / 'prepare.json').read_text())
            receipt['files']['initramfs.cpio'] = vm.digest(archive)
            (bundle / 'prepare.json').write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, 'initramfs differs'):
                vm.verify_bundle(bundle)

    def test_run_requires_real_child_pass_nonce_and_orderly_kernel_poweroff(self):
        self.assertTrue(vm.analyze_result(self.passing_log(), self.nonce, 0)['native_runtime_test_passed'])
        bad_logs = [
            self.passing_log().replace(vm.SELFTEST_PASS.encode(), b'not run'),
            self.passing_log().replace(vm.SELFTEST_ABI_PASS.encode(), b'not run'),
            self.passing_log().replace(vm.SELFTEST_ABI_PASS.encode(), vm.SELFTEST_PASS.encode()),
            self.passing_log().replace(vm.HDF_SELFTEST_PASS.encode(), b'not run'),
            self.passing_log() + vm.HDF_SELFTEST_PASS.encode() + b'\n',
            self.passing_log().replace(b'child_exit=0', b'child_exit=1'),
            self.passing_log().replace(self.nonce.encode(), b'c' * 32),
            self.passing_log().replace(b'reboot: Power down', b'still running'),
            self.passing_log() + b'Kernel panic - not syncing\n',
            self.passing_log() + (vm.PREFIX + 'FAIL nonce=' + self.nonce + '\n').encode(),
            self.passing_log() + (vm.PREFIX + f'PASS nonce={self.nonce} child_exit=0 machine=aarch64 policy=permissive-vm-only\n').encode(),
            self.passing_log() + (vm.PREFIX + 'POWEROFF nonce=' + 'c' * 32 + '\n').encode(),
        ]
        for log in bad_logs:
            with self.subTest(log=log):
                self.assertFalse(vm.analyze_result(log, self.nonce, 0)['native_runtime_test_passed'])
        for options in ({'returncode': 1}, {'returncode': 0, 'timed_out': True},
                        {'returncode': 0, 'log_limit': True}):
            self.assertFalse(vm.analyze_result(self.passing_log(), self.nonce, **options)['native_runtime_test_passed'])

    def test_hdf_success_requires_independent_nonce_bound_child_exit_after_its_pass(self):
        log = self.passing_log()
        token_marker = (vm.PREFIX + f'TOKEN_CHILD_PASS nonce={self.nonce} child_exit=0').encode()
        hdf_marker = (vm.PREFIX + f'HDF_CHILD_PASS nonce={self.nonce} child_exit=0').encode()
        success = vm.analyze_result(log, self.nonce, 0)
        self.assertTrue(success['hdf_child_exit_zero'])
        self.assertTrue(success['token_binder_child_exit_zero'])
        self.assertTrue(success['hdf_core_test_passed'])
        for failed in (
            log.replace(token_marker, b'token child did not report exit'),
            log.replace(hdf_marker, b'hdf child did not report exit'),
            log.replace(hdf_marker, hdf_marker.replace(b'child_exit=0', b'child_exit=1')),
            log.replace(hdf_marker, hdf_marker.replace(self.nonce.encode(), b'c' * 32)),
            log + hdf_marker + b'\n',
            log.replace(vm.HDF_SELFTEST_PASS.encode(), b'')
               .replace(hdf_marker, hdf_marker + b'\n' + vm.HDF_SELFTEST_PASS.encode()),
        ):
            with self.subTest(log=failed):
                result = vm.analyze_result(failed, self.nonce, 0)
                self.assertFalse(result['native_runtime_test_passed'])
                self.assertFalse(result['hdf_core_test_passed'])

    def test_command_uses_only_kernel_initramfs_no_disks_or_network(self):
        command = vm.qemu_command('/usr/bin/qemu-system-aarch64', '/tmp/bundle')
        for value in ('virt', 'cortex-a57', '-nographic', '-nodefaults', '-no-reboot'):
            self.assertIn(value, command)
        self.assertNotIn('-drive', command)
        self.assertNotIn('-hda', command)
        self.assertEqual(command[command.index('-nic') + 1], 'none')
        self.assertIn('hmos.disposable_vm=1', command[-1])
        self.assertIn('enforcing=0', command[-1])
        self.assertNotIn('selinux=0', command[-1])

    def test_failed_qemu_exit_keeps_log_and_explicit_failed_receipt(self):
        class FailedProcess:
            def poll(self): return 7
            def wait(self): return 7
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); bundle = root / 'bundle'; bundle.mkdir()
            (bundle / 'prepare.json').write_text('{}')
            prepared = {'nonce': self.nonce, 'files': {'Image': 'fixture'}, 'provider_source_evidence': {'scope':'failed-process-fixture-only'}}
            with patch.object(vm, 'verify_bundle', return_value=prepared), \
                    patch.object(vm, 'tool_path', return_value='/fixture/qemu'), \
                    patch.object(vm.subprocess, 'Popen', return_value=FailedProcess()) as launch:
                result = vm.run(bundle, root / 'run', disposable=True)
            self.assertEqual(result['status'], 'failed')
            self.assertFalse(result['native_runtime_test_passed'])
            self.assertFalse(result['physical_tapas_tested'])
            self.assertFalse(result['harmonyos7_abi_verified'])
            self.assertFalse(result['hdf_core_test_passed'])
            self.assertFalse(result['hdf_queued_system_events_tested'])
            self.assertFalse(result['hdf_pm_completion_tested'])
            self.assertEqual(result['qemu_returncode'], 7)
            self.assertTrue((root / 'run/console.log').is_file())
            self.assertEqual(json.loads((root / 'run/result.json').read_text())['status'], 'failed')
            self.assertEqual(launch.call_args.kwargs['stdin'], vm.subprocess.DEVNULL)


if __name__ == '__main__':
    unittest.main()
