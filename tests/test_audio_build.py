# SPDX-License-Identifier: MIT
"""Host logic/ELF-fixture tests. These do not claim a kernel/audio compilation."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('audio_build', Path(__file__).resolve().parents[1] / 'tools/audio_build.py')
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


def elf_fixture(path, name=None, release='6.18.32-test', depends='', machine=183, vermagic=None):
    """Minimal synthetic ELF .modinfo container; never an executable driver."""
    path = Path(path)
    name = name or a.normalize(path.name)
    strings = b'\0.shstrtab\0.modinfo\0'
    vermagic = release + ' SMP mod_unload aarch64' if vermagic is None else vermagic
    info = (f'name={name}\0vermagic={vermagic}\0depends={depends}\0').encode()
    data = bytearray(64)
    data[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HH', data, 16, 1, machine)
    data.extend(strings)
    info_offset = len(data)
    data.extend(info)
    table_offset = len(data)
    data.extend(b'\0' * 64)
    data.extend(struct.pack('<IIQQQQIIQQ', 1, 3, 0, 0, 64, len(strings), 0, 0, 1, 0))
    data.extend(struct.pack('<IIQQQQIIQQ', 11, 1, 0, 0, info_offset, len(info), 0, 0, 1, 0))
    struct.pack_into('<Q', data, 40, table_offset)
    struct.pack_into('<HHH', data, 58, 64, 3, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class AudioBuildTests(unittest.TestCase):
    def export_fixture(self, root):
        """Real Git tree with the upstream link bytes/mode and scope anchors."""
        repo = Path(root) / 'work/repo'
        repo.mkdir(parents=True)
        def git(*args):
            return subprocess.run(['git', '-C', str(repo), *args], check=True,
                                  text=True, capture_output=True).stdout.strip()
        git('init', '-q'); git('config', 'user.name', 'Audio fixture')
        git('config', 'user.email', 'fixture@invalid')
        source = repo / 'audio'
        for relative, before, _ in a.SCOPE_EDITS:
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(before)
        (source / 'oplus').symlink_to('../../../oplus/kernel/audio')
        git('add', '.'); git('commit', '-qm', 'pinned link layout fixture')
        return repo, source, git, git('rev-parse', 'HEAD')

    def selected_fixture(self, root):
        root = Path(root)
        for module, (descriptor, option) in a.REQUIRED.items():
            path = root / descriptor
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('a') as stream:
                stream.write(f'obj-$(CONFIG_{option}) += {module[:-3]}.o\n')
        branch = ('ifeq ($(CONFIG_ARCH_KHAJE), y)\n'
                  '\tinclude $(AUDIO_ROOT)/config/bengalauto.conf\nendif\n')
        for descriptor in {item[0] for item in a.REQUIRED.values()}:
            path = root / descriptor
            path.write_text(branch + path.read_text())
        options = sorted({item[1] for item in a.REQUIRED.values()})
        directory = root / 'config'; directory.mkdir()
        (directory / 'bengalauto.conf').write_text(''.join(f'CONFIG_{opt}=m\n' for opt in options))
        (directory / 'bengalautoconf.h').write_text(''.join(f'#define CONFIG_{opt} 1\n' for opt in options))
        return {str(path.relative_to(root)): a.digest(path) for path in directory.iterdir()}

    def output_fixture(self, root):
        root = Path(root)
        source = root / 'audio-kernel'; source.mkdir()
        for module in a.REQUIRED:
            elf_fixture(source / module)
        (source / 'modules.order').write_text(''.join(str(source / name) + '\n' for name in a.REQUIRED))
        (source / 'Module.symvers').write_text('0x12345678\tfixture\taudio\tEXPORT_SYMBOL\n')
        log = root / 'build.log'; log.write_text('  MODPOST ' + str(source / 'Module.symvers') + '\n')
        return source, log

    def test_exact_25_modules_keep_separate_amplifier_gaps(self):
        self.assertEqual(len(a.REQUIRED), 25)
        self.assertIn('stub_dlkm.ko', a.REQUIRED)
        self.assertEqual(a.REQUIRED['machine_dlkm.ko'][1], 'SND_SOC_BENGAL')
        self.assertEqual(a.REQUIRED['swr_ctrl_dlkm.ko'][1], 'SOUNDWIRE_MSTR_CTRL')
        self.assertEqual(a.REQUIRED['wcd_core_dlkm.ko'][1], 'WCD9XXX_CODEC_CORE_V2')
        self.assertTrue({'fs1815_dlkm.ko', 'aw87xxx_dlkm.ko', 'sipa_dlkm.ko'}.isdisjoint(a.REQUIRED))

    def test_config_is_data_with_exports_comments_disabled_and_strings(self):
        result = a.config('export CONFIG_AUDIO=m\n//CONFIG_OLD=m\n# CONFIG_OFF is not set\n'
                          'CONFIG_LIMIT=0x10\nCONFIG_TEXT="value \\"quote\\""\n', True)
        self.assertEqual(result, {'CONFIG_AUDIO': 'm', 'CONFIG_OFF': 'n',
                                  'CONFIG_LIMIT': '0x10', 'CONFIG_TEXT': '"value \\"quote\\""'})
        for text in ('CONFIG_X=y\nCONFIG_X=m\n', 'CONFIG_X=$(touch /tmp/no)\n',
                     'CONFIG_X=y; false\n', 'source other\n'):
            with self.assertRaises(ValueError): a.config(text, True)
        with self.assertRaises(ValueError): a.config('export CONFIG_X=y\n')

    def test_real_mixed_case_kconfig_symbols_and_autoconf_are_preserved(self):
        # Real GKI names: Kconfig identifiers are not restricted to uppercase.
        text = ('CONFIG_FONT_8x16=y\nCONFIG_FONT_8x8=m\n'
                '# CONFIG_FONT_6x10 is not set\nCONFIG_PANIC_TIMEOUT=-1\n')
        expected = {'CONFIG_FONT_8x16': 'y', 'CONFIG_FONT_8x8': 'm',
                    'CONFIG_FONT_6x10': 'n', 'CONFIG_PANIC_TIMEOUT': '-1'}
        self.assertEqual(a.config(text), expected)
        a.verify_kernel_autoconf(expected, '#define CONFIG_FONT_8x16 1\n'
                                 '#define CONFIG_FONT_8x8_MODULE 1\n#define CONFIG_PANIC_TIMEOUT -1\n')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            a.config(text + 'CONFIG_FONT_8x16=n\n')
        with self.assertRaises(ValueError):
            a.verify_kernel_autoconf(expected, '#define CONFIG_FONT_8x16 1\n')
        for invalid in ('CONFIG_FONT_8x16=y; false\n',
                        'CONFIG_FONT_8x16=$(touch /tmp/no)\n',
                        'CONFIG_FONT_8x16-name=y\n'):
            with self.assertRaises(ValueError):
                a.config(invalid)

    def test_selected_bengal_config_and_exact_declarations_are_both_required(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            hashes = self.selected_fixture(source)
            with patch.object(a, 'PINNED_CONFIG', hashes):
                selected = a.verify_selection(source)
                self.assertEqual(selected['CONFIG_SND_SOC_BENGAL'], 'm')
                descriptor = source / 'asoc/Kbuild'
                descriptor.write_text(descriptor.read_text().replace('obj-$(CONFIG_SND_SOC_BENGAL)',
                                                                      'obj-$(CONFIG_SND_SOC_KALAMA)'))
                with self.assertRaisesRegex(ValueError, 'exact module'): a.verify_selection(source)
            with self.assertRaisesRegex(ValueError, 'configuration drift'): a.verify_selection(source)

    def test_config_header_contains_current_data_and_no_compatibility_code(self):
        text, omitted = a.config_header({'CONFIG_BASE': 'y'},
            {'CONFIG_BASE': 'y', 'CONFIG_SOC': 'm', 'CONFIG_ARCH_CANOE': 'y',
             'CONFIG_ARCH_KHAJE': 'y', 'CONFIG_OPLUS_HS_G_DET': 'y'})
        self.assertIn('#define CONFIG_SOC_MODULE 1', text)
        self.assertIn('#define CONFIG_ARCH_KHAJE 1', text)
        self.assertNotIn('CONFIG_BASE', text)
        self.assertEqual(omitted, ['CONFIG_ARCH_CANOE', 'CONFIG_OPLUS_HS_G_DET'])
        for token in ('static inline', 'iommu_present', 'SOC_SINGLE_MULTI_EXT', 'return 0', '#undef'):
            self.assertNotIn(token, text)

    def test_actual_kernel_autoconf_must_agree_with_current_config(self):
        actual = {'CONFIG_MODULES': 'y', 'CONFIG_SND_SOC': 'm', 'CONFIG_OFF': 'n',
                  'CONFIG_TEXT': '"data"', 'CONFIG_NUMBER': '128'}
        text = ('#define CONFIG_MODULES 1\n#define CONFIG_SND_SOC_MODULE 1\n'
                '#define CONFIG_TEXT "data"\n#define CONFIG_NUMBER 128\n')
        a.verify_kernel_autoconf(actual, text)
        for stale in (text.replace('CONFIG_SND_SOC_MODULE', 'CONFIG_SND_SOC'),
                      text + '#define CONFIG_OFF 1\n', text.replace('128', '64')):
            with self.assertRaisesRegex(ValueError, 'autoconf/config mismatch'):
                a.verify_kernel_autoconf(actual, stale)

    def test_scope_edits_require_exact_single_anchors_and_preserve_api_behavior(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for relative, before, _ in a.SCOPE_EDITS:
                path = root / relative; path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('unrelated prefix\n' + before + 'unrelated suffix\n')
            records = a.adapt_scope(root)
            self.assertEqual(len(records), 4)
            for relative, before, after in a.SCOPE_EDITS:
                self.assertEqual((root / relative).read_text(), 'unrelated prefix\n' + after + 'unrelated suffix\n')
            with self.assertRaisesRegex(ValueError, 'anchor changed'): a.adapt_scope(root)

    def test_generated_shell_invokes_only_actual_audio_target_with_modpost_strict(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            script = root / 'build.sh'
            script.write_text(a.build_shell(root, root / 'audio-kernel', root / 'vendor-config.h', 3))
            subprocess.run(['bash', '-n', str(script)], check=True)
            # Execute generated shell through a fake make: this verifies shell
            # argument/control flow, not compilation or module functionality.
            fake = root / 'make'
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\necho "ERROR: modpost: synthetic missing symbol" >&2\nexit 19\n')
            fake.chmod(0o755)
            log = root / 'build.log'
            rc = a.invoke_build(script, log, {'PATH': str(root) + ':/usr/bin:/bin'})
            self.assertEqual(rc, 19)
            args = log.read_text().splitlines()
            self.assertIn('MODNAME=audio_dlkm', args)
            self.assertIn('CONFIG_ARCH_KHAJE=y', args)
            self.assertIn('M=' + str(root / 'audio-kernel'), args)
            self.assertIn('modules', args)
            self.assertIn('-j3', args)
            self.assertIn('KBUILD_MODPOST_WARN=', args)
            self.assertNotIn('KBUILD_MODPOST_WARN=0', args)
            self.assertIn('ERROR: modpost: synthetic missing symbol', args)
            self.assertFalse(any('tp-autoconf' in line or 'KALAMA' in line or '-Wno-error' in line for line in args))
            with self.assertRaises(ValueError): a.build_shell(root, root / 'space path', root / 'h', 1)
            with self.assertRaises(ValueError): a.build_shell(root, root / 'src', root / 'h', 5)

    def test_inherited_make_and_compiler_overrides_are_not_used(self):
        with patch.dict(os.environ, {'MAKEFLAGS': '-i', 'KBUILD_MODPOST_WARN': '1',
                                     'KCFLAGS': '-DFORGED', 'KBUILD_EXTRA_SYMBOLS': '/stale'}):
            env = a.build_env('/tmp/audio-fixture')
        self.assertNotIn('MAKEFLAGS', env)
        self.assertNotIn('KCFLAGS', env)
        self.assertNotIn('KBUILD_MODPOST_WARN', env)
        self.assertEqual(env['KBUILD_GENDWARFKSYMS_STABLE'], '1')
        self.assertTrue(env['PATH'].startswith('/tmp/audio-fixture/k618/ws/' + a.CLANG))

    def test_export_uses_pristine_pinned_git_blobs_not_dirty_working_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); repo = root / 'repo'; repo.mkdir()
            def git(*args):
                return subprocess.run(['git', '-C', str(repo), *args], check=True,
                                      text=True, capture_output=True).stdout.strip()
            git('init', '-q'); git('config', 'user.name', 'Audio fixture')
            git('config', 'user.email', 'fixture@invalid')
            source = repo / 'audio'; source.mkdir(); (source / 'Kbuild').write_text('pinned bytes\n')
            git('add', '.'); git('commit', '-qm', 'source fixture')
            revision = git('rev-parse', 'HEAD')
            (source / 'Kbuild').write_text('dirty prior adaptations\n')
            result = a.export_source(repo, root / 'fresh', revision, 'audio')
            self.assertEqual((root / 'fresh/Kbuild').read_text(), 'pinned bytes\n')
            self.assertEqual(result['files']['Kbuild'], a.digest(root / 'fresh/Kbuild'))
            self.assertEqual(result['git_tree'], git('rev-parse', revision + ':audio'))
            self.assertEqual((source / 'Kbuild').read_text(), 'dirty prior adaptations\n')
            with self.assertRaises(ValueError): a.export_source(repo, root / 'fresh', revision, 'audio')
            with self.assertRaises(ValueError): a.export_source(repo, root / 'other', '0' * 40, 'audio')

    def test_export_omits_exact_oplus_link_with_provenance_without_dereferencing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo, source, git, revision = self.export_fixture(root)
            outside = root / 'oplus/kernel/audio'; outside.mkdir(parents=True)
            (outside / 'Kbuild').write_text('outside destination must remain untouched\n')
            before = a.inventory(outside)
            parent = root / 'work/export'; parent.mkdir()
            destination = parent / 'audio-kernel'
            with patch.object(a, 'OPLUS', revision), patch.object(a, 'AUDIO', 'audio'):
                result = a.export_source(repo, destination, revision, 'audio')
            self.assertFalse((destination / 'oplus').exists())
            self.assertFalse((destination / 'oplus').is_symlink())
            self.assertTrue((source / 'oplus').is_symlink())
            self.assertEqual(a.inventory(outside), before)
            self.assertEqual(set(result['files']), {item[0] for item in a.SCOPE_EDITS})
            expected = {'path': 'oplus', **a.EXCLUDED_SOURCE_LINKS['oplus'],
                        'payload_sha256': hashlib.sha256(
                            b'../../../oplus/kernel/audio').hexdigest()}
            self.assertEqual(result['excluded_entries'], [expected])
            self.assertEqual(git('ls-tree', revision + ':audio', 'oplus'),
                             '120000 blob 7376bd1c65c0da378ef8caacbbafdc093fa05a13\toplus')
            self.assertEqual(len(a.adapt_scope(destination)), 4)
            self.assertNotIn('oplus/', (destination / 'Kbuild').read_text())
            self.assertNotIn('/oplus/', (destination / 'asoc/Kbuild').read_text())

    def test_export_rejects_changed_extra_links_and_gitlinks(self):
        for changed in ('target', 'regular', 'extra-link', 'gitlink', 'missing'):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                repo, source, git, revision = self.export_fixture(root)
                if changed in ('target', 'regular', 'missing'):
                    (source / 'oplus').unlink()
                    if changed == 'target':
                        (source / 'oplus').symlink_to('../../../different/audio')
                    elif changed == 'regular':
                        (source / 'oplus').write_text('../../../oplus/kernel/audio')
                    git('add', '-A')
                elif changed == 'extra-link':
                    (source / 'unreviewed').symlink_to('../../../oplus/kernel/audio')
                    git('add', '-A')
                else:
                    git('update-index', '--add', '--cacheinfo', '160000,' + revision + ',audio/gitlink')
                git('commit', '-qm', 'changed entry fixture')
                revision = git('rev-parse', 'HEAD')
                with patch.object(a, 'OPLUS', revision), patch.object(a, 'AUDIO', 'audio'):
                    with self.assertRaisesRegex(ValueError, 'excluded audio link|unsafe audio Git entry'):
                        a.export_source(repo, root / 'fresh', revision, 'audio')
                self.assertFalse((root / 'fresh').exists())

    def test_export_omission_requires_pinned_context_and_exact_blob_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo, _, _, revision = self.export_fixture(root)
            with self.assertRaisesRegex(ValueError, 'unsafe audio Git entry'):
                a.export_source(repo, root / 'unapproved-context', revision, 'audio')
            real_git = a.git
            def altered_blob(repository, *args):
                return b'../../../changed/audio' if args[:2] == ('cat-file', 'blob') else real_git(repository, *args)
            with patch.object(a, 'OPLUS', revision), patch.object(a, 'AUDIO', 'audio'), \
                    patch.object(a, 'git', side_effect=altered_blob):
                with self.assertRaisesRegex(ValueError, 'excluded audio link payload changed'):
                    a.export_source(repo, root / 'altered-blob', revision, 'audio')

    def test_export_rejects_changed_archive_links_and_unexpected_directories(self):
        for changed in ('target', 'hardlink', 'duplicate', 'traversal', 'missing'):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                repo, _, _, revision = self.export_fixture(root)
                member = tarfile.TarInfo('oplus')
                member.type = tarfile.SYMTYPE
                member.linkname = '../../../oplus/kernel/audio'
                members = [member]
                if changed == 'target':
                    member.linkname = '../../../different/audio'
                elif changed == 'hardlink':
                    member.type = tarfile.LNKTYPE
                elif changed == 'duplicate':
                    members.append(member)
                elif changed == 'traversal':
                    member.name = '../outside'; member.type = tarfile.DIRTYPE
                else:
                    members = []
                with patch.object(a, 'OPLUS', revision), patch.object(a, 'AUDIO', 'audio'), \
                        patch.object(a.tarfile, 'open') as archive:
                    archive.return_value.__enter__.return_value = members
                    with self.assertRaisesRegex(ValueError, 'archive link changed|duplicate audio archive|'
                                                'Unexpected audio archive directory|Incomplete pinned'):
                        a.export_source(repo, root / 'fresh', revision, 'audio')
                self.assertFalse((root / 'fresh/oplus').exists())
                self.assertFalse((root / 'fresh/oplus').is_symlink())

    def test_partial_outputs_nonzero_make_or_warning_modpost_never_pass(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, log = self.output_fixture(temporary)
            with self.assertRaisesRegex(ValueError, 'exit 7'):
                a.verify_outputs(source, temporary, '6.18.32-test', 7, log)
            log.write_text(log.read_text() + 'WARNING: modpost: unresolved synthetic symbol\n')
            with self.assertRaisesRegex(ValueError, 'global modpost'):
                a.verify_outputs(source, temporary, '6.18.32-test', 0, log)
            log.write_text('  MODPOST ' + str(source / 'Module.symvers') + '\n')
            (source / 'q6_dlkm.ko').unlink()
            with self.assertRaisesRegex(ValueError, 'Missing exact audio'):
                a.verify_outputs(source, temporary, '6.18.32-test', 0, log)

    def test_output_verifier_requires_aarch64_current_release_and_exact_modname(self):
        with tempfile.TemporaryDirectory() as temporary:
            source, log = self.output_fixture(temporary)
            modules, providers = a.verify_outputs(source, temporary, '6.18.32-test', 0, log)
            self.assertEqual(len(modules), 25)
            self.assertEqual(providers, {})
            path = source / 'wcd937x_dlkm.ko'
            elf_fixture(path, machine=62)
            with self.assertRaisesRegex(ValueError, 'AArch64'):
                a.verify_outputs(source, temporary, '6.18.32-test', 0, log)
            elf_fixture(path, release='6.18.31-stale')
            with self.assertRaisesRegex(ValueError, 'identity/vermagic'):
                a.verify_outputs(source, temporary, '6.18.32-test', 0, log)
            elf_fixture(path, vermagic='')
            with self.assertRaisesRegex(ValueError, 'identity/vermagic'):
                a.verify_outputs(source, temporary, '6.18.32-test', 0, log)
            elf_fixture(path, name='wrong_codec')
            with self.assertRaisesRegex(ValueError, 'identity/vermagic'):
                a.verify_outputs(source, temporary, '6.18.32-test', 0, log)

    def test_recursive_real_dependency_closure_and_ambiguity_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); source, log = self.output_fixture(root)
            elf_fixture(source / 'q6_dlkm.ko', depends='qcom_scm')
            with self.assertRaisesRegex(ValueError, 'dependency module absent: qcom_scm'):
                a.verify_outputs(source, root, '6.18.32-test', 0, log)
            dep = root / 'k618/soc/qcom-scm.ko'; elf_fixture(dep, depends='qcom_smem')
            with self.assertRaisesRegex(ValueError, 'dependency module absent: qcom_smem'):
                a.verify_outputs(source, root, '6.18.32-test', 0, log)
            elf_fixture(dep, vermagic='')
            with self.assertRaisesRegex(ValueError, 'wrong identity/release'):
                a.verify_outputs(source, root, '6.18.32-test', 0, log)
            elf_fixture(dep, depends='qcom_smem')
            elf_fixture(root / 'k618/out-gki/qcom_smem.ko')
            _, providers = a.verify_outputs(source, root, '6.18.32-test', 0, log)
            self.assertEqual(set(providers), {'qcom_scm', 'qcom_smem'})
            elf_fixture(root / 'k618/out-gki/qcom-scm.ko', depends='different')
            with self.assertRaisesRegex(ValueError, 'Ambiguous compiled'):
                a.verify_outputs(source, root, '6.18.32-test', 0, log)

    def test_failure_retains_report_and_no_successful_module_payload(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(a, 'validate_inputs', side_effect=ValueError('actual prerequisite missing')):
                self.assertEqual(a.run(temporary), 2)
            report = json.loads((Path(temporary) / 'tapas-audio-report.json').read_text())
            self.assertEqual(report['status'], 'preparation-failed')
            self.assertFalse(report['all_required_modules_compiled'])
            self.assertFalse(report['harmonyos7_runtime_verified'])
            self.assertFalse(report['hdi_verified'])
            self.assertTrue(Path(report['build_log']).exists())
            self.assertFalse((Path(report['attempt']) / 'modules').exists())

    def test_clear_only_known_25_names_and_refuse_all_symlinks_before_deletion(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); target = root / 'k618/tpmods'; target.mkdir(parents=True)
            audio = target / 'q6_dlkm.ko'; audio.write_text('stale audio')
            other = target / 'msm_drm.ko'; other.write_text('unrelated display')
            symlink = target / 'gpr_dlkm.ko'; symlink.symlink_to(other)
            with self.assertRaisesRegex(ValueError, 'symlink/non-file'): a.clear_published(root)
            self.assertTrue(audio.exists())
            self.assertEqual(other.read_text(), 'unrelated display')
            symlink.unlink()
            self.assertEqual(a.clear_published(root), [str(audio)])
            self.assertFalse(audio.exists())
            self.assertEqual(other.read_text(), 'unrelated display')

    def test_publish_exactly_verified_25_and_not_support_or_partial_outputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); source, log = self.output_fixture(root)
            outputs, _ = a.verify_outputs(source, root, '6.18.32-test', 0, log)
            elf_fixture(source / 'platform_dlkm.ko')
            outputs['platform_dlkm.ko'] = {'path': str(source / 'platform_dlkm.ko'),
                                          'sha256': a.digest(source / 'platform_dlkm.ko'),
                                          'modinfo': {'depends': ['']}}
            published = a.publish_verified(root, outputs)
            self.assertEqual(set(published), set(a.REQUIRED))
            self.assertEqual(len(list((root / 'k618/tpmods').glob('*.ko'))), 25)
            self.assertFalse((root / 'k618/tpmods/platform_dlkm.ko').exists())
            for name, record in published.items():
                self.assertEqual(record['sha256'], a.digest(record['path']))
                self.assertEqual(Path(record['path']).name, name)
            with self.assertRaisesRegex(ValueError, 'recreated'): a.publish_verified(root, outputs)
            a.clear_published(root)
            outputs.pop('q6_dlkm.ko')
            with self.assertRaisesRegex(ValueError, 'incomplete audio'): a.publish_verified(root, outputs)
            self.assertEqual(list((root / 'k618/tpmods').glob('*.ko')), [])

    def test_transitive_support_publication_and_pinned_receipt_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); source, log = self.output_fixture(root)
            outputs, _ = a.verify_outputs(source, root, '6.18.32-test', 0, log)
            outputs['q6_dlkm.ko']['modinfo']['depends'] = ['platform_dlkm']
            for name, depends in (('platform_dlkm.ko', 'audio_clk'), ('audio_clk.ko', ''), ('unneeded.ko', '')):
                elf_fixture(source / name, depends=depends)
                outputs[name] = {'path': str(source / name), 'sha256': a.digest(source / name),
                                 'modinfo': a.elf_modinfo(source / name)}
            published = a.publish_verified(root, outputs)
            support = {name: item for name, item in published.items() if name not in a.REQUIRED}
            self.assertEqual(set(support), {'platform_dlkm.ko', 'audio_clk.ko'})
            self.assertNotIn('unneeded.ko', published)
            record = {'schema': 1, 'gate': a.GATE, 'tool_sha256': a.digest(a.__file__),
                      'all_required_modules_compiled': True, 'required': sorted(a.REQUIRED),
                      'source_receipt': {'commit': a.OPLUS},
                      'inputs': {'source_pins': {'k618/ws/common': a.ACK,
                                 'k618/src/oplus-modules': a.OPLUS,
                                 'k618/ws/prebuilts/clang/host/linux-x86': a.CLANG_REVISION}},
                      'modules': outputs, 'published_modules': published, 'published_support_modules': support}
            a.write_json(root / 'tapas-audio-report.json', record)
            (root / 'k618/tpmods/platform_dlkm.ko').write_text('foreign replacement')
            with self.assertRaisesRegex(ValueError, 'support bytes changed'):
                a.clear_published(root)
            self.assertTrue((root / 'k618/tpmods/q6_dlkm.ko').exists())
            (root / 'k618/tpmods/platform_dlkm.ko').write_bytes((source / 'platform_dlkm.ko').read_bytes())
            paths = a.clear_published(root)
            self.assertEqual(len(paths), 27)
            self.assertEqual(list((root / 'k618/tpmods').glob('*.ko')), [])

    def test_forged_support_receipt_cannot_remove_foreign_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); foreign = root / 'foreign.ko'; foreign.write_text('keep')
            a.write_json(root / 'tapas-audio-report.json', {'published_support_modules':
                         {'foreign.ko': {'path': str(foreign), 'sha256': a.digest(foreign), 'bytes': 4}}})
            with self.assertRaisesRegex(ValueError, 'validate previous'):
                a.clear_published(root)
            self.assertEqual(foreign.read_text(), 'keep')

    def test_full_failed_attempt_executes_generated_shell_and_retains_compiler_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            old = root / 'k618/tpmods/q6_dlkm.ko'; old.parent.mkdir(parents=True)
            old.write_text('old module cannot satisfy failed invocation')
            prerequisite = root / 'prepared-config'; prerequisite.write_text('current bytes\n')
            paths = {'fixture': prerequisite}
            inputs = {'input_files': {'fixture': {'path': str(prerequisite), 'sha256': a.digest(prerequisite)}},
                      'kernel_config': {}, 'vendor_config': {}, 'kernel_release': '6.18.32-test'}
            def source_fixture(repository, source):
                source.mkdir(); (source / 'source.c').write_text('source fixture\n')
                return {'git_tree': 'fixture-tree', 'commit': a.OPLUS,
                        'archive_sha256': 'fixture-archive', 'files': a.inventory(source)}
            fake = root / 'make'
            fake.write_text('#!/bin/sh\nfor arg in "$@"; do case "$arg" in M=*) source=${arg#M=};; esac; done\n'
                            'printf "partial not ELF" > "$source/q6_dlkm.ko"\n'
                            'echo "ERROR: modpost: synthetic unresolved DSP symbol" >&2\nexit 23\n')
            fake.chmod(0o755)
            with patch.object(a, 'validate_inputs', return_value=(paths, inputs)), \
                 patch.object(a, 'export_source', side_effect=source_fixture), \
                 patch.object(a, 'verify_selection', return_value={}), \
                 patch.object(a, 'adapt_scope', return_value=[]), \
                 patch.object(a, 'apply_port', return_value={}), \
                 patch.object(a, 'build_env', return_value={'PATH': str(root) + ':/usr/bin:/bin'}):
                self.assertEqual(a.run(root), 2)
            report = json.loads((root / 'tapas-audio-report.json').read_text())
            self.assertEqual(report['status'], 'compile-failed')
            self.assertEqual(report['build_exit_code'], 23)
            self.assertEqual(len(report['partial_module_paths']), 1)
            self.assertIn('synthetic unresolved DSP symbol', Path(report['build_log']).read_text())
            self.assertFalse(report['all_required_modules_compiled'])
            self.assertFalse((Path(report['attempt']) / 'modules').exists())
            self.assertEqual(report['cleared_previous_outputs'], [str(old)])
            self.assertFalse(old.exists())
            self.assertNotIn('published_modules', report)


if __name__ == '__main__':
    unittest.main()
