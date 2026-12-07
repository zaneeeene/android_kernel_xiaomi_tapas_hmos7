# SPDX-License-Identifier: MIT
"""Apply real frozen PDR patches to exact offline public preimages.

No kernel/module/firmware execution or Git HEAD fixture is needed. Tests cover
source preparation and receipt rejection only, not PDR transport or runtime.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('pdr_build', ROOT / 'tools/pdr_build.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


class PdrBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='pdr-source-check-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def source(self, provider='ack', destination=None):
        target = destination or self.root / ('source-' + provider)
        shutil.copytree(p.SPEC / 'preimages' / provider, target)
        (target / 'untouched-sentinel').write_bytes(b'unrelated source must stay unchanged\n')
        return target

    def copied_manifest(self):
        target = self.root / 'copied-manifest'
        target.mkdir()
        record, _ = p.load_manifest()
        for name in [p.MANIFEST] + [v['patch']['path'] for v in record['providers'].values()]:
            shutil.copyfile(p.SPEC / name, target / name)
        return target

    def mutate_manifest(self, directory, edit):
        target = directory / p.MANIFEST
        value = json.loads(target.read_text()); edit(value)
        target.write_text(json.dumps(value))
        return value

    def test_frozen_corrected_patch_hashes_two_file_maps_and_bounded_13_check_snapshot(self):
        record, identity = p.load_manifest()
        self.assertEqual(identity, p.digest(p.SPEC / p.MANIFEST))
        self.assertEqual(record['providers']['ack']['patch']['sha256'], 'e908121f4bebfd2755cc3f8e0ae63a9b8b00848eaad26e26bb3372c8464fd7f6')
        self.assertEqual(record['providers']['soc']['patch']['sha256'], '215f9c7614b9f4de45a3f6e922655296976391be4d5ddaf2fc5324fac28f986c')
        self.assertEqual(record['preparation_review_snapshot']['host_source_contract_checks'], 13)
        self.assertTrue(record['preparation_review_snapshot']['limitations'])
        for provider in ('ack', 'soc'):
            self.assertEqual(p.observed_files(p.SPEC / 'preimages' / provider), p.PINNED_BEFORE[provider])
            self.assertEqual(set(record['providers'][provider]['after']), set(p.FILES))

    def test_real_ack_patch_and_complete_readbacks_without_git_head_or_metadata_in_source(self):
        source = self.source()
        record = p.prepare('ack', source)
        self.assertEqual(record['status'], 'prepared-source-only')
        self.assertEqual(p.observed_files(source), record['verified_after_files'])
        self.assertEqual(p.verify_source('ack', source), record)
        self.assertFalse((source / '.git').exists())
        self.assertEqual((source / 'untouched-sentinel').read_bytes(), b'unrelated source must stay unchanged\n')
        self.assertFalse(record['git_head_inspected'])
        self.assertFalse(record['kernel_compile_verified'])

    def test_real_soc_timer_adjusted_patch_and_disabled_header_honest_unsupported(self):
        source = self.source('soc')
        result = p.prepare('soc', source)
        self.assertEqual(p.observed_files(source), result['verified_after_files'])
        self.assertIn('timer_container_of(', (source / p.FILES[0]).read_text())
        self.assertIn('timer_delete_sync(', (source / p.FILES[0]).read_text())
        self.assertIn('return ERR_PTR(-EOPNOTSUPP);', (source / p.FILES[1]).read_text())

    def test_ignored_parent_and_inherited_git_environment_cannot_make_git_apply_skip(self):
        outer = self.root / 'outer'; outer.mkdir()
        subprocess.run(['git', 'init', '-q', '--template=', str(outer)], check=True, capture_output=True)
        (outer / '.gitignore').write_text('ignored/\n')
        ignored = outer / 'ignored'; ignored.mkdir()
        source = self.source(destination=ignored / 'provider')
        with patch.dict(os.environ, {'GIT_DIR':str(outer / '.git'),
                                    'GIT_WORK_TREE':str(outer),
                                    'GIT_INDEX_FILE':str(outer / 'wrong-index')}):
            result = p.prepare('ack', source)
        self.assertEqual(p.observed_files(source), result['verified_after_files'])
        self.assertFalse((outer / 'wrong-index').exists())
        self.assertFalse((outer / '.git/index').exists())
        self.assertFalse((source / '.git').exists())

    def test_idempotence_requires_same_receipt_and_postbytes_and_performs_no_write(self):
        source = self.source(); result = p.prepare('ack', source)
        targets = [source / x for x in (*p.FILES, p.DEFAULT_RECEIPT)]
        before = {str(x): (x.read_bytes(), x.stat().st_mtime_ns) for x in targets}
        with patch.object(p.subprocess, 'run', side_effect=AssertionError('no Git call on verified idempotence')):
            self.assertEqual(p.prepare('ack', source), result)
            self.assertEqual(p.verify_source('ack', source), result)
        self.assertEqual(before, {str(x): (x.read_bytes(), x.stat().st_mtime_ns) for x in targets})

    def test_known_postimage_without_matching_receipt_is_not_adopted(self):
        source = self.source(); p.prepare('ack', source)
        receipt = source / p.DEFAULT_RECEIPT
        receipt.unlink()
        with self.assertRaises(OSError): p.prepare('ack', source)
        self.assertFalse(receipt.exists())
        receipt.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'exact current'): p.prepare('ack', source)

    def test_every_receipt_field_is_required_and_extra_or_promoted_claims_fail(self):
        source = self.source(); value = p.prepare('ack', source); receipt = source / p.DEFAULT_RECEIPT
        for name in value:
            changed = dict(value); changed.pop(name); receipt.write_text(json.dumps(changed))
            with self.subTest(missing=name), self.assertRaisesRegex(ValueError, 'exact current'):
                p.verify_source('ack', source)
        for changed in (dict(value, extra='not allowed'), dict(value, kernel_compile_verified=True),
                        dict(value, verified_after_files={p.FILES[0]: value['verified_after_files'][p.FILES[0]]})):
            receipt.write_text(json.dumps(changed))
            with self.assertRaises(ValueError): p.verify_source('ack', source)
        receipt.write_text(json.dumps(value)[:-1] + ',"provider":"soc"}')
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON'): p.verify_source('ack', source)

    def test_wrong_variant_unknown_preimage_mixed_or_postimage_drift_fail_closed(self):
        source = self.source()
        with self.assertRaisesRegex(ValueError, 'unknown, mixed or drifted'): p.prepare('soc', source)
        original = (source / p.FILES[0]).read_bytes()
        (source / p.FILES[0]).write_bytes(original + b'changed')
        with self.assertRaises(ValueError): p.prepare('ack', source)
        self.assertFalse((source / p.DEFAULT_RECEIPT).exists())
        (source / p.FILES[0]).write_bytes(original); p.prepare('ack', source)
        (source / p.FILES[1]).write_bytes((p.SPEC / 'preimages/ack' / p.FILES[1]).read_bytes())
        with self.assertRaises(ValueError): p.prepare('ack', source)
        with self.assertRaises(ValueError): p.verify_source('ack', source)

    def test_receipt_json_types_cannot_alias_integers_booleans_or_floats(self):
        source = self.source(); original = p.prepare('ack', source)
        target = source / p.DEFAULT_RECEIPT
        for field, value in (('schema', True), ('schema', 1.0),
                             ('kernel_compile_verified', 0),
                             ('complete_allowed_file_set_verified', 1)):
            changed = dict(original, **{field: value})
            target.write_text(json.dumps(changed))
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, 'exact current'):
                p.verify_source('ack', source)
        changed = json.loads(json.dumps(original))
        changed['verified_after_files'][p.FILES[0]]['bytes'] = float(changed['verified_after_files'][p.FILES[0]]['bytes'])
        target.write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError, 'exact current'):
            p.verify_source('ack', source)

    def test_receipt_left_after_source_reset_is_checked_and_application_is_redone(self):
        source = self.source(); before = p.prepare('ack', source)
        receipt_bytes = (source / p.DEFAULT_RECEIPT).read_bytes()
        for name in p.FILES: (source / name).write_bytes((p.SPEC / 'preimages/ack' / name).read_bytes())
        with self.assertRaises(ValueError): p.verify_source('ack', source)
        after = p.prepare('ack', source)
        self.assertEqual(after, before)
        self.assertEqual((source / p.DEFAULT_RECEIPT).read_bytes(), receipt_bytes)

    def test_symlink_components_hardlinks_and_receipt_source_alias_are_rejected(self):
        source = self.source()
        header = source / p.FILES[1]; saved = header.read_bytes(); header.unlink()
        elsewhere = self.root / 'other-header'; elsewhere.write_bytes(saved); header.symlink_to(elsewhere)
        with self.assertRaises(ValueError): p.prepare('ack', source)
        header.unlink(); header.write_bytes(saved)
        if hasattr(os, 'link'):
            link = self.root / 'hardlink'; os.link(header, link)
            with self.assertRaises(ValueError): p.prepare('ack', source)
            link.unlink()
        with self.assertRaisesRegex(ValueError, 'cannot replace'): p.prepare('ack', source, source / p.FILES[0])
        receipt = source / p.DEFAULT_RECEIPT; receipt.symlink_to(self.root / 'missing')
        with self.assertRaises(ValueError): p.prepare('ack', source)
        receipt.unlink()
        root_link = self.root / 'root-link'; root_link.symlink_to(source, target_is_directory=True)
        with self.assertRaises(ValueError): p.prepare('ack', root_link)

    def test_manifest_omissions_extra_paths_wrong_identity_and_bad_patch_hash_reject(self):
        directory = self.copied_manifest(); original = (directory / p.MANIFEST).read_text()
        edits = [lambda r:r['allowed_files'].pop(), lambda r:r['providers'].pop('soc'),
                 lambda r:r['providers']['ack']['before'].pop(p.FILES[0]),
                 lambda r:r['providers']['ack']['after'].update({'outside':{'bytes':1,'sha256':'0'*64}}),
                 lambda r:r['providers']['soc']['source_identity'].update({'base_commit':'0'*40}),
                 lambda r:r['providers']['ack']['patch'].update({'sha256':'0'*64}),
                 lambda r:r['providers']['ack']['patch'].update({'path':'../outside.patch'})]
        for edit in edits:
            (directory / p.MANIFEST).write_text(original); self.mutate_manifest(directory, edit)
            with self.assertRaises(ValueError): p.load_manifest(directory)

    def test_patch_cannot_add_third_path_even_when_its_manifest_digest_is_updated(self):
        directory = self.copied_manifest(); manifest, _ = p.load_manifest(directory)
        patch_path = directory / manifest['providers']['ack']['patch']['path']
        patch_path.write_text(patch_path.read_text() + '\ndiff --git a/escape b/escape\n--- /dev/null\n+++ b/escape\n@@ -0,0 +1 @@\n+unallowed\n')
        self.mutate_manifest(directory, lambda r:r['providers']['ack']['patch'].update({'sha256':p.digest(patch_path)}))
        source = self.source()
        with self.assertRaisesRegex(ValueError, 'exactly both'): p.prepare('ack', source, manifest_root=directory)
        self.assertFalse((source / 'escape').exists())

    def test_copied_overlay_cli_needs_only_manifest_and_two_patches_not_preimages_or_githead(self):
        directory = self.copied_manifest(); source = self.source()
        receipt = self.root / 'explicit-receipt.json'
        for action in ('prepare', 'verify-source'):
            result = subprocess.run([sys.executable, str(ROOT / 'tools/pdr_build.py'), action,
                '--provider','ack','--source-root',str(source),'--receipt',str(receipt),
                '--manifest-root',str(directory)], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['manifest_sha256'], p.digest(directory / p.MANIFEST))
        self.assertFalse((source / p.DEFAULT_RECEIPT).exists())

    def test_git_exit_zero_noop_cannot_publish_receipt_without_actual_postimages(self):
        source = self.source()
        def no_application(command, **kw): return subprocess.CompletedProcess(command, 0, '', '')
        with patch.object(p.subprocess, 'run', side_effect=no_application), self.assertRaisesRegex(ValueError, 'complete expected postimages'):
            p.prepare('ack', source)
        self.assertFalse((source / p.DEFAULT_RECEIPT).exists())
        self.assertEqual(p.observed_files(source), p.PINNED_BEFORE['ack'])


if __name__ == '__main__': unittest.main()
