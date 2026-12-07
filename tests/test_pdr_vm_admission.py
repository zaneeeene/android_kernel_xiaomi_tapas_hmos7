# SPDX-License-Identifier: MIT
"""Current common-provider source evidence cannot be omitted from VM admission."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pdr_fixture import provider_artifact
import test_native_vm as basic_tests

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('pdr_native_vm', ROOT / 'tools/native_vm.py')
vm = importlib.util.module_from_spec(spec); spec.loader.exec_module(vm)


class PdrVmAdmissionTests(unittest.TestCase):
    def test_complete_actual_source_evidence_for_both_providers_has_no_compile_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = provider_artifact(Path(tmp) / 'candidate')
            result = vm.verify_provider_evidence(root)
            self.assertEqual(set(result['providers']), {'ack','soc'})
            self.assertFalse(result['kernel_compile_verified'])
            self.assertFalse(result['module_crc_closure_verified'])
            self.assertFalse(result['physical_runtime_verified'])

    def test_omitted_variant_receipt_or_file_fails_even_if_other_variant_is_valid(self):
        for provider in ('ack','soc'):
            for name in vm.PROVIDER_FILES:
                with self.subTest(provider=provider,name=name), tempfile.TemporaryDirectory() as tmp:
                    root = provider_artifact(Path(tmp) / 'candidate')
                    (root / vm.PROVIDER_ROOTS[provider] / name).unlink()
                    with self.assertRaises((OSError,ValueError)): vm.verify_provider_evidence(root)

    def test_changed_source_cannot_be_adopted_by_rewriting_receipt_post_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = provider_artifact(Path(tmp) / 'candidate')
            source = root / vm.PROVIDER_ROOTS['soc']
            header = source / vm.pdr.FILES[1]; header.write_bytes(header.read_bytes()+b'changed')
            marker = source / vm.pdr.DEFAULT_RECEIPT; record = json.loads(marker.read_text())
            record['verified_after_files'][vm.pdr.FILES[1]] = {'bytes':header.stat().st_size,'sha256':vm.digest(header)}
            marker.write_text(json.dumps(record))
            with self.assertRaises(ValueError): vm.verify_provider_evidence(root)

    def test_snapshot_manifest_must_equal_current_selected_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = provider_artifact(Path(tmp) / 'candidate')
            marker = root / 'common-provider/manifest.json'; marker.write_text(marker.read_text()+'\n')
            with self.assertRaisesRegex(ValueError,'current selected'): vm.verify_provider_evidence(root)

    def test_native_declaration_only_does_not_bypass_real_prepare_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); fixture = basic_tests.NativeVmTests()
            config, marker = fixture.config_and_receipt(root)
            self.assertEqual(vm.verify_native(config,marker)['required_common_provider'], vm.provider_requirement())
            image = root / 'Image'; data = bytearray(64);data[56:60]=b'ARM\x64';image.write_bytes(data)
            with patch.object(vm.subprocess,'run') as compiler, self.assertRaisesRegex(ValueError,'both actual common provider'):
                vm.prepare(image,config,marker,root/'uapi',root/'must-stay-absent',disposable=True)
            compiler.assert_not_called();self.assertFalse((root/'must-stay-absent').exists())

    def test_historical_eight_patch_kernel_refused_after_common_requirement_selection(self):
        historical = json.loads((ROOT/'provenance/native-kernel-47799487292.json').read_text())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); fixture = basic_tests.NativeVmTests();config, marker = fixture.config_and_receipt(root)
            marker.write_text(json.dumps({'schema':1,'stack_sha256':historical['stack_sha256'],
                'base_ack_commit':historical['ack_commit'],'patches':historical['patches']}))
            with self.assertRaisesRegex(ValueError,'reviewed current stack'):vm.verify_native(config,marker)


if __name__ == '__main__':unittest.main()
