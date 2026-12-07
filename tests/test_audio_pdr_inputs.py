# SPDX-License-Identifier: MIT
"""Real source preparation plus synthetic ELF metadata; no kernel is loaded."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from pdr_fixture import provider_artifact
from test_module_abi import module_elf

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('audio_pdr_inputs', ROOT / 'tools/audio_build.py')
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)

CONFIG = {'CONFIG_QCOM_PDR_HELPERS': 'm', 'CONFIG_QCOM_PDR_MSG': 'm'}
SYMBOLS = ('pdr_add_service_lookup', 'pdr_add_lookup', 'pdr_handle_alloc',
           'pdr_handle_release', 'pdr_restart_pd')


class AudioPdrInputTests(unittest.TestCase):
    def fixture(self, root):
        provider_artifact(root)
        build = root / 'build'
        for provider, output, owner in (
            ('ack', build / 'k618/out-gki', 'drivers/soc/qcom/pdr_interface'),
            ('soc', build / 'k618/soc', 'pdr_interface'),
        ):
            path = output / (owner + '.ko')
            path.parent.mkdir(parents=True, exist_ok=True)
            exports = {name: {'crc': index + (20 if provider == 'soc' else 10), 'flags': 1}
                       for index, name in enumerate(SYMBOLS)}
            path.write_bytes(module_elf('pdr_interface', exports=exports))
            (output / 'Module.symvers').write_text(''.join(
                f"0x{row['crc']:08x}\t{name}\t{owner}\tEXPORT_SYMBOL_GPL\t\n"
                for name, row in exports.items()))
        return build

    def verify(self, build):
        return a.validate_pdr_inputs(build, CONFIG, CONFIG, '6.18.32-test')

    def test_both_current_source_receipts_and_actual_elf_export_metadata_required(self):
        with tempfile.TemporaryDirectory() as temporary:
            build = self.fixture(Path(temporary))
            paths, result = self.verify(build)
            self.assertEqual(len(paths), 15)
            self.assertEqual(set(result['providers']), {'ack', 'soc'})
            self.assertNotEqual(result['providers']['ack']['exports'], result['providers']['soc']['exports'])
            for record in result['providers'].values():
                self.assertEqual(set(record['exports']), set(SYMBOLS))
            for flag in ('source_to_compiled_module_causality_verified',
                         'selected_consumer_crc_closure_verified', 'module_load_verified',
                         'physical_runtime_verified'):
                self.assertIs(result[flag], False)
            self.assertTrue(all(path.is_file() for path in paths.values()))

    def test_missing_stale_or_drifted_source_cannot_be_substituted_by_built_symbol(self):
        for changed in ('missing-receipt', 'stale-header', 'changed-receipt', 'missing-provider'):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temporary:
                build = self.fixture(Path(temporary))
                source = build / 'k618/soc'
                receipt = source / '.hmos-pdr-source.json'
                if changed == 'missing-receipt':
                    receipt.unlink()
                elif changed == 'stale-header':
                    shutil.copyfile(ROOT / 'patches/pdr/preimages/soc/include/linux/soc/qcom/pdr.h',
                                    source / 'include/linux/soc/qcom/pdr.h')
                elif changed == 'changed-receipt':
                    record = json.loads(receipt.read_text())
                    record['kernel_compile_verified'] = True
                    receipt.write_text(json.dumps(record))
                else:
                    shutil.rmtree(build / 'k618/ws/common')
                with self.assertRaises((OSError, ValueError)):
                    self.verify(build)

    def test_both_real_configurations_must_select_provider_and_message_modules(self):
        with tempfile.TemporaryDirectory() as temporary:
            build = self.fixture(Path(temporary))
            for provider in ('ack', 'soc'):
                for option in CONFIG:
                    for value in ('n', 'y', None):
                        changed = dict(CONFIG, **{option: value})
                        configs = (changed, CONFIG) if provider == 'ack' else (CONFIG, changed)
                        with self.subTest(provider=provider, option=option, value=value):
                            with self.assertRaisesRegex(ValueError, 'configured PDR modules'):
                                a.validate_pdr_inputs(build, *configs, '6.18.32-test')

    def test_wrong_missing_duplicate_or_non_gpl_symvers_exports_fail(self):
        for changed in ('missing', 'owner', 'duplicate', 'crc', 'license', 'namespace'):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temporary:
                build = self.fixture(Path(temporary))
                path = build / 'k618/soc/Module.symvers'
                rows = path.read_text().splitlines(keepends=True)
                row = rows[0]
                if changed == 'missing':
                    rows = rows[1:]
                elif changed == 'owner':
                    rows[0] = row.replace('\tpdr_interface\t', '\tqcom_pdr_msg\t')
                elif changed == 'duplicate':
                    rows.append(row.replace('\tpdr_interface\t', '\tother_provider\t'))
                elif changed == 'crc':
                    rows[0] = row.replace('0x00000014', '0x12345678')
                elif changed == 'license':
                    rows[0] = row.replace('EXPORT_SYMBOL_GPL', 'EXPORT_SYMBOL')
                else:
                    rows[0] = row.rstrip('\n') + 'OTHER\n'
                path.write_text(''.join(rows))
                with self.assertRaisesRegex(ValueError, 'built export/CRC metadata mismatch'):
                    self.verify(build)

    def test_symbol_row_cannot_replace_actual_provider_elf_exports_or_release(self):
        for changed in ('missing-file', 'missing-export', 'wrong-name', 'wrong-release'):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temporary:
                build = self.fixture(Path(temporary))
                path = build / 'k618/soc/pdr_interface.ko'
                if changed == 'missing-file':
                    path.unlink()
                else:
                    exports = {name: {'crc': index + 20, 'flags': 1}
                               for index, name in enumerate(SYMBOLS)}
                    if changed == 'missing-export':
                        exports.pop(SYMBOLS[0])
                    data = module_elf('wrong' if changed == 'wrong-name' else 'pdr_interface', exports=exports)
                    if changed == 'wrong-release':
                        data = data.replace(b'6.18.32-test', b'6.18.31-test')
                    path.write_bytes(data)
                with self.assertRaises((OSError, ValueError)):
                    self.verify(build)

    def test_all_source_receipt_patch_tool_and_module_inputs_are_hash_monitored(self):
        with tempfile.TemporaryDirectory() as temporary:
            build = self.fixture(Path(temporary))
            paths, _ = self.verify(build)
            # These paths feed run()'s existing post-build input hash loop.
            before = {name: a.digest(path) for name, path in paths.items()}
            receipt_name = 'pdr_soc_.hmos-pdr-source.json'
            path = paths[receipt_name]
            path.write_text(path.read_text() + '\n')
            self.assertNotEqual(a.digest(path), before[receipt_name])
            self.assertIn('pdr_preparation_tool', paths)
            self.assertIn('pdr_export_audit_tool', paths)
            self.assertIn('pdr_manifest', paths)
            for provider in ('ack', 'soc'):
                self.assertIn('pdr_' + provider + '_module', paths)
                self.assertIn('pdr_' + provider + '_patch', paths)

    def test_generated_overlay_loads_its_own_helpers_and_checks_abi_helper_reuse(self):
        spec = importlib.util.spec_from_file_location('audio_pdr_overlay', ROOT / 'tools/kernel_stack.py')
        k = importlib.util.module_from_spec(spec); spec.loader.exec_module(k)
        with tempfile.TemporaryDirectory() as temporary:
            overlay, _ = k.prepare_overlay(temporary, native_abi=False)
            script = overlay / 'kernel-6.18/hmos_audio_build.py'
            spec = importlib.util.spec_from_file_location('copied_audio_pdr', script)
            copied = importlib.util.module_from_spec(spec); spec.loader.exec_module(copied)
            for name in ('pdr_build', 'module_abi'):
                helper = copied.build_support_module(name)
                self.assertEqual(Path(helper.__file__), script.with_name('hmos_' + name + '.py'))
                self.assertEqual(a.digest(helper.__file__), a.digest(ROOT / 'tools' / (name + '.py')))
            helper = script.with_name('hmos_module_abi.py')
            helper.write_text('changed helper\n')
            with self.assertRaisesRegex(ValueError, 'modified'):
                k.prepare_overlay(temporary, native_abi=False)


if __name__ == '__main__':
    unittest.main()
