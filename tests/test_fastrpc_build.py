# SPDX-License-Identifier: MIT
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('fastrpc_build', ROOT / 'tools/fastrpc_build.py')
f = importlib.util.module_from_spec(spec)
spec.loader.exec_module(f)


def fixture_elf(release='6.18.32-test', name='frpc_adsprpc', compatible='qcom,msm-fastrpc-rpmsg'):
    """Synthetic parser fixture, never evidence that FastRPC compiled."""
    sections = [('.shstrtab', b'', 3), ('.modinfo',
                 (f'name={name}\0vermagic={release} SMP\0depends=qcom_scm\0'
                  f'alias=of:N*T*C{compatible}C*\0').encode(), 1),
                ('.gnu.linkonce.this_module', b'fixture-module', 1), ('.symtab', b'fixture-symbols', 2)]
    names = b'\0' + b''.join(name.encode() + b'\0' for name, _, _ in sections)
    sections[0] = (sections[0][0], names, 3)
    data = bytearray(64)
    data[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HH', data, 16, 1, 183)
    descriptors = [bytes(64)]
    for name, payload, kind in sections:
        offset = len(data)
        data.extend(payload)
        descriptors.append(struct.pack('<IIQQQQIIQQ', names.index(name.encode()), kind, 0, 0,
                                       offset, len(payload), 0, 0, 1, 0))
    struct.pack_into('<Q', data, 40, len(data))
    struct.pack_into('<HHH', data, 58, 64, len(descriptors), 1)
    data.extend(b''.join(descriptors))
    return data


class FastRPCBuildTests(unittest.TestCase):
    def test_pinned_complete_source_and_real_safety_findings(self):
        record = f.source_check()
        self.assertEqual(len(record['source_files']), 14)
        self.assertFalse(record['coverage_eligible'])
        self.assertFalse(record['module_compiled'])
        self.assertFalse(record['harmonyos7_runtime_verified'])
        self.assertEqual({x['id'] for x in record['safety_blockers']}, {
            'scm-reclaim-before-release', 'scm-input-validation', 'cache-and-iova-semantics',
            'dma-reservation-locking', 'memory-owner-provider'})
        self.assertEqual(record['target_reference']['artifact_sha256'],
                         '80178083ca03f9c6726a85d863dd5b6500a270a84779b5e765477fa27afc00c4')
        self.assertFalse(record['target_reference_revalidated'])

    def test_source_wrong_head_or_dirty_checkout_fails(self):
        original = f.git
        for kind in ('head', 'dirty', 'inventory', 'bytes'):
            with self.subTest(kind=kind):
                def altered(path, *args):
                    if kind == 'head' and args == ('rev-parse', 'HEAD'):
                        return b'0' * 40
                    if kind == 'dirty' and args[0] == 'status':
                        return b' M patches/adsprpc-515/adsprpc.c'
                    if kind == 'inventory' and args[0] == 'ls-tree':
                        return b''
                    data = original(path, *args)
                    return data + b'changed' if kind == 'bytes' and args[0] == 'show' else data
                with mock.patch.object(f, 'git', side_effect=altered), self.assertRaises(ValueError):
                    f.source_check()

    def test_materialize_keeps_driver_bytes_and_uses_exact_stock_kbuild(self):
        before = f.source_check()['source_files']
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'source'
            result = f.materialize(source)
            for name, item in before.items():
                path = source / ('Kbuild.carried' if name == 'Kbuild' else name)
                self.assertEqual(f.digest(path), item['sha256'])
            text = (source / 'Kbuild').read_text()
            self.assertIn('obj-m += frpc-adsprpc.o', text)
            self.assertIn('frpc-adsprpc-y := adsprpc.o adsprpc_rpmsg.o adsprpc_compat.o', text)
            self.assertIn('-Werror -Wmissing-prototypes -Wmissing-declarations', text)
            self.assertIn('-DCONFIG_MSM_ADSPRPC_MODULE=1', text)
            self.assertNotIn('-Wno-', text)
            self.assertNotIn('adsprpc_socket.o', text)
            self.assertEqual(json.loads((source / 'source-receipt.json').read_text()), result)
            with self.assertRaises(FileExistsError):
                f.materialize(source)
        self.assertEqual(f.source_check()['source_files'], before)

    def test_manifest_rejects_output_pin_path_and_object_changes(self):
        baseline = json.loads(f.SPEC.read_text())
        for key, value in (('module', 'fastrpc.ko'), ('ack_commit', '0' * 40),
                           ('status', 'working'), ('objects', ['adsprpc_socket.o']),
                           ('files', [{'path': '../escape'}]), ('safety_blockers', [])):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as temp:
                data = dict(baseline)
                data[key] = value
                path = Path(temp) / 'source.json'
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    f.manifest(path)

    def test_reference_drift_and_wrong_target_are_not_certified(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(ValueError):
                f.source_check(references=root)
            path = root / 'bad.dtb'
            path.write_bytes(b'wrong DTB')
            with self.assertRaisesRegex(ValueError, 'target-reference'):
                f.source_check(target_dtb=path)

    def test_config_input_is_data_and_actual_dependency_is_required(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / '.config'
            path.write_text('CONFIG_QCOM_MEM_BUF_DEV=m\n# CONFIG_QCOM_LAZY_MAPPING is not set\n')
            values = f.config(path)
            f.check_options(values, f.manifest()['required_vendor_config'], 'SoC')
            self.assertEqual(values['CONFIG_QCOM_LAZY_MAPPING'], 'n')
            for text in ('CONFIG_QCOM_MEM_BUF_DEV=n\n', '# absent\n'):
                path.write_text(text)
                with self.assertRaisesRegex(ValueError, 'QCOM_MEM_BUF_DEV'):
                    f.check_options(f.config(path), f.manifest()['required_vendor_config'], 'SoC')
            for text in ('CONFIG_X=$(shell true)\n', '#define CONFIG_X 1\nCONFIG_X=y\nCONFIG_X=m\n',
                         'CONFIG_X=y\n# CONFIG_X is not set\n'):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    f.config(path)

    def test_real_symbol_crc_conflicts_and_absence_fail(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first, second = root / 'gki.symvers', root / 'soc.symvers'
            first.write_text('0x12345678\tmem_buf_dma_buf_exclusive_owner\tdrivers/mem_buf\tEXPORT_SYMBOL_GPL\n')
            second.write_text(first.read_text())
            self.assertIn('mem_buf_dma_buf_exclusive_owner', f.exports([first, second]))
            second.write_text(first.read_text().replace('0x12345678', '0x87654321'))
            with self.assertRaisesRegex(ValueError, 'Conflicting'):
                f.exports([first, second])
            second.write_text('fixture-symbols\n')
            with self.assertRaisesRegex(ValueError, 'Malformed'):
                f.exports([second])

    def input_fixture(self, root):
        spec = f.manifest()
        base = root / 'k618'
        kernel, soc = base / 'ws/common', base / 'soc'
        for path in (kernel, soc):
            path.mkdir(parents=True)
            (path / '.git').write_text('test identity fixture only\n')
        # Header fixture hashes are injected only into this isolated validator
        # test. Pinned production reference hashes are exercised independently.
        for item in spec['references']:
            if not item['path'].startswith('include/'):
                continue
            path = (kernel if item['repository'] == 'ack' else soc) / item['path']
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture ' + item['path'] + '\n')
            item['sha256'] = f.digest(path)
        config = {key: values[0] for key, values in spec['required_kernel_config'].items()}
        output = base / 'out-gki'
        (output / 'include/config').mkdir(parents=True)
        (output / 'include/generated').mkdir()
        (output / '.config').write_text(''.join('CONFIG_' + k + '=' + v + '\n' for k, v in config.items()))
        (output / 'include/generated/autoconf.h').write_text(
            ''.join('#define CONFIG_' + k + ('_MODULE' if v == 'm' else '') + ' 1\n'
                    for k, v in config.items()))
        (output / 'include/config/kernel.release').write_text('6.18.32-fixture\n')
        symbols = ['0x12345678\t' + key + '\tprovider\tEXPORT_SYMBOL_GPL\n'
                   for key in spec['required_exports']]
        (output / 'Module.symvers').write_text(''.join(symbols[:-1]))
        (soc / 'Module.symvers').write_text(symbols[-1])
        (base / 'soc-kconfig').mkdir()
        (base / 'soc-kconfig/.config').write_text('CONFIG_QCOM_MEM_BUF_DEV=m\nCONFIG_QCOM_LAZY_MAPPING=y\n')
        for name in ('clang', 'ld.lld'):
            path = base / 'ws' / f.CLANG / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('#!/bin/sh\nexit 1\n')
            path.chmod(0o700)
        def git_identity(path, *args):
            if args == ('rev-parse', 'HEAD^{tree}'):
                return spec['soc_target_tree'].encode()
            return (f.ACK if Path(path) == kernel else f.CLANG_REV).encode()
        return spec, git_identity

    def test_preflight_requires_actual_headers_config_toolchain_and_exports(self):
        for defect in ('valid', 'header', 'owner-option', 'owner-export', 'autoconf', 'release', 'compiler'):
            with self.subTest(defect=defect), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                manifest, identities = self.input_fixture(root)
                base = root / 'k618'
                if defect == 'header':
                    (base / 'soc/include/linux/mem-buf.h').write_text('changed')
                if defect == 'owner-option':
                    (base / 'soc-kconfig/.config').write_text('CONFIG_QCOM_MEM_BUF_DEV=n\n')
                if defect == 'owner-export':
                    path = base / 'out-gki/Module.symvers'
                    path.write_text('\n'.join(line for line in path.read_text().splitlines()
                                               if 'mem_buf_dma_buf_exclusive_owner' not in line) + '\n')
                if defect == 'autoconf':
                    (base / 'out-gki/include/generated/autoconf.h').write_text('#define CONFIG_MADE_UP 1\n')
                if defect == 'release':
                    (base / 'out-gki/include/config/kernel.release').write_text('5.15-fixture\n')
                if defect == 'compiler':
                    (base / 'ws' / f.CLANG / 'clang').chmod(0o600)
                with (mock.patch.object(f, 'manifest', return_value=manifest),
                      mock.patch.object(f, 'git', side_effect=identities)):
                    if defect == 'valid':
                        paths, inputs, header = f.validate_inputs(root)
                        self.assertIn('soc_symvers', paths)
                        self.assertEqual(inputs['dependency_exports']['mem_buf_dma_buf_exclusive_owner'],
                                         ['0x12345678', 'provider'])
                        self.assertIn('#define CONFIG_QCOM_MEM_BUF_DEV_MODULE 1', header)
                        self.assertNotIn('return', header)
                        self.assertNotIn('CONFIG_QCOM_SCM', header)
                    else:
                        with self.assertRaises(ValueError):
                            f.validate_inputs(root)

    def test_command_enforces_actual_make_and_modpost_and_sanitized_environment(self):
        command = f.build_command('/tmp/build', '/tmp/build/source', 4)
        self.assertIn('W=1', command)
        self.assertIn('KBUILD_MODPOST_WARN=', command)
        self.assertIn('KBUILD_MODPOST_NOFINAL=', command)
        self.assertIn('modules', command)
        self.assertIn('KBUILD_EXTRA_SYMBOLS=/tmp/build/k618/soc/Module.symvers', command)
        self.assertNotIn('-k', command)
        self.assertFalse(any('-Wno-' in part for part in command))
        for key in ('KBUILD_MODPOST_WARN', 'KCFLAGS', 'CFLAGS_MODULE', 'MAKEFLAGS', 'LD_PRELOAD'):
            with mock.patch.dict(os.environ, {key: 'unsafe'}):
                self.assertNotIn(key, f.build_env('/tmp/build'))
        for jobs in (0, 5):
            with self.assertRaises(ValueError):
                f.build_command('/tmp/build', '/tmp/source', jobs)
        for path in ('/tmp/a b', '/tmp/a$(x)', '/tmp/a#comment'):
            with self.assertRaises(ValueError):
                f.build_command(path, '/tmp/source', 1)

    def test_output_identity_is_exact_and_never_coverage_evidence(self):
        for kind in ('valid', 'arch', 'release', 'name', 'compatible', 'bounds', 'sections'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                data = fixture_elf(release='wrong' if kind == 'release' else '6.18.32-test',
                                   name='fastrpc' if kind == 'name' else 'frpc_adsprpc',
                                   compatible='qcom,fastrpc' if kind == 'compatible' else 'qcom,msm-fastrpc-rpmsg')
                if kind == 'arch':
                    struct.pack_into('<H', data, 18, 62)
                if kind == 'bounds':
                    struct.pack_into('<Q', data, 40, len(data) + 1)
                if kind == 'sections':
                    data = data.replace(b'.symtab\0', b'.badtab\0')
                path = root / f.MODULE
                path.write_bytes(data)
                if kind == 'valid':
                    record = f.output_identity(path, '6.18.32-test')
                    self.assertEqual(record['modinfo']['name'], ['frpc_adsprpc'])
                    self.assertFalse(record['coverage_eligible'])
                else:
                    with self.assertRaises(ValueError):
                        f.output_identity(path, '6.18.32-test')

    def test_diagnose_requires_resource_boundary_and_retains_exact_preflight_error(self):
        for guard in ('', '1'):
            with self.subTest(guard=guard), tempfile.TemporaryDirectory() as temp:
                with mock.patch.dict(os.environ, {'K618_LIMITS_VERIFIED': guard}):
                    code, result, receipt = f.diagnose(temp)
                self.assertEqual(code, 2)
                self.assertFalse(result['make_invoked'])
                self.assertFalse(result['module_compiled'])
                self.assertFalse(result['coverage_eligible'])
                self.assertIsNone(result['make_exit_code'])
                self.assertEqual(json.loads(receipt.read_text()), result)
                self.assertIn('resource boundary' if not guard else 'Missing prepared FastRPC ACK', result['error'])

    def invoke_fixture(self, root, make_rc=0, output=True, drift=False):
        def stage(destination, _integration):
            destination.mkdir()
            (destination / 'Kbuild').write_text(f.kbuild())
            return {'generated_files': {'Kbuild': f.digest(destination / 'Kbuild')},
                    'safety_blockers': f.manifest()['safety_blockers']}
        def fake_make(command, **_kwargs):
            source = Path(next(part[2:] for part in command if part.startswith('M=')))
            if output:
                (source / f.MODULE).write_bytes(fixture_elf())
            if drift:
                (source / 'Kbuild').write_text('changed')
            return subprocess.CompletedProcess(command, make_rc)
        with (mock.patch.dict(os.environ, {'K618_LIMITS_VERIFIED': '1'}),
              mock.patch.object(f, 'materialize', side_effect=stage),
              mock.patch.object(f, 'validate_inputs', return_value=([], {'input_files': {},
                                'kernel_release': '6.18.32-test'}, '/* config only */\n')),
              mock.patch.object(f.subprocess, 'run', side_effect=fake_make)):
            return f.diagnose(root)

    def test_make_or_modpost_failure_cannot_be_hidden_by_existing_output(self):
        with tempfile.TemporaryDirectory() as temp:
            code, result, receipt = self.invoke_fixture(Path(temp), make_rc=9)
            self.assertEqual(code, 9)
            self.assertEqual(result['make_exit_code'], 9)
            self.assertFalse(result['module_compiled'])
            self.assertFalse(result['coverage_eligible'])
            self.assertEqual(len(result['candidate_outputs']), 1)
            self.assertEqual(json.loads(receipt.read_text()), result)

    def test_even_successful_compiler_result_is_quarantined_and_returns_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            code, result, _ = self.invoke_fixture(root)
            self.assertEqual(code, 2)
            self.assertTrue(result['module_compiled'])
            self.assertEqual(result['status'], 'compiled-diagnostic-blocked-unsafe')
            self.assertFalse(result['coverage_eligible'])
            self.assertFalse(result['secure_world_verified'])
            self.assertFalse((root / 'k618/soc' / f.MODULE).exists())
            self.assertFalse((root / 'k618/tpmods' / f.MODULE).exists())

    def test_missing_output_or_input_drift_rejects_make_zero(self):
        for kwargs in ({'output': False}, {'drift': True}):
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as temp:
                code, result, _ = self.invoke_fixture(Path(temp), **kwargs)
                self.assertEqual(code, 2)
                self.assertFalse(result['module_compiled'])
                self.assertEqual(result['make_exit_code'], 0)
                self.assertEqual(result['status'], 'compiler-diagnostic-failed')

    def test_cli_source_failure_writes_a_failure_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            receipt = Path(temp) / 'result.json'
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/fastrpc_build.py'),
                                     'source-check', '--integration', temp, '--receipt', str(receipt)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(receipt.read_text())['status'], 'source-check-failed')


if __name__ == '__main__':
    unittest.main()
