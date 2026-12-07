# SPDX-License-Identifier: MIT
"""Synthetic ELF/metadata fixtures do not load modules or emulate a kernel."""
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('module_abi', ROOT / 'tools/module_abi.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def module_elf(name='consumer', versions=None, strong=None, weak=(), exports=None,
               depends='', license='GPL v2', namespaces=(), softdep=None, basic_override=None):
    """Build the pinned final ET_REL metadata layout; no executable machine code."""
    versions = {'module_layout': 1, 'core': 2} if versions is None else versions
    strong = set(versions) - {'module_layout'} if strong is None else set(strong)
    exports = {} if exports is None else exports
    basic = {n: c for n, c in versions.items() if len(n) < 56}
    if basic_override is not None:
        basic = basic_override
    modinfo = [('name', name), ('vermagic', '6.18.32-test SMP modversions aarch64'),
               ('depends', depends), ('license', license)]
    modinfo += [('import_ns', ns) for ns in namespaces]
    if softdep:
        modinfo += [('softdep', softdep)]
    sections = [('', b'', 0), ('.text', b'\0' * 4, 1),
                ('.modinfo', b''.join((k + '=' + v).encode() + b'\0' for k, v in modinfo), 1),
                ('__versions', b''.join(struct.pack('<Q', crc) + n.encode().ljust(56, b'\0')
                                        for n, crc in basic.items()), 1),
                ('__version_ext_crcs', b''.join(struct.pack('<I', c) for c in versions.values()), 1),
                ('__version_ext_names', b''.join(n.encode() + b'\0' for n in versions) + b'\0', 1),
                ('__ksymtab', b'\0' * (12 * len(exports)), 1),
                ('__kcrctab', b''.join(struct.pack('<I', r['crc']) for r in exports.values()), 1),
                ('__kflagstab', bytes(r.get('flags', 0) for r in exports.values()), 1)]
    strings = bytearray(b'\0')
    symbols = [(0, 0, 0, 0, 0, 0)]
    def symbol(label, section, value=0, binding=0):
        offset = len(strings)
        strings.extend(label.encode() + b'\0')
        symbols.append((offset, binding << 4, 0, section, value, 0))
    export_strings = bytearray()
    for i, (symbol_name, row) in enumerate(exports.items()):
        symbol(symbol_name, 1, binding=1)
        symbol('__ksymtab_' + symbol_name, 6, 12 * i)
        symbol('__crc_' + symbol_name, 7, 4 * i)
        symbol('__flags_' + symbol_name, 8, i)
        symbol('__kstrtab_' + symbol_name, 9, len(export_strings))
        export_strings.extend(symbol_name.encode() + b'\0')
        symbol('__kstrtabns_' + symbol_name, 9, len(export_strings))
        export_strings.extend(row.get('namespace', '').encode() + b'\0')
    for name in sorted(strong):
        symbol(name, 0, binding=1)
    for name in weak:
        symbol(name, 0, binding=2)
    sections.extend([('__ksymtab_strings', bytes(export_strings), 1),
                     ('.strtab', bytes(strings), 3),
                     ('.symtab', b''.join(struct.pack('<IBBHQQ', *s) for s in symbols), 2)])
    names = bytearray(b'\0')
    name_offsets = [0]
    for name, _, _ in sections[1:]:
        name_offsets.append(len(names)); names.extend(name.encode() + b'\0')
    name_offsets.append(len(names)); names.extend(b'.shstrtab\0')
    sections.append(('.shstrtab', bytes(names), 3))
    blob = bytearray(64)
    blob[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HHI', blob, 16, 1, 183, 1)
    struct.pack_into('<H', blob, 52, 64)
    headers = []
    for i, (_, data, kind) in enumerate(sections):
        blob.extend(b'\0' * (-len(blob) % 8))
        offset = len(blob)
        blob.extend(data)
        headers.append((name_offsets[i], kind, 0, 0, offset, len(data),
                        10 if kind == 2 else 0, 0, 1, 24 if kind == 2 else 0))
    blob.extend(b'\0' * (-len(blob) % 8)); table = len(blob)
    blob.extend(b''.join(struct.pack('<IIQQQQIIQQ', *h) for h in headers))
    struct.pack_into('<Q', blob, 40, table)
    struct.pack_into('<HHH', blob, 58, 64, len(sections), len(sections) - 1)
    return bytes(blob)


class ModuleAbiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.artifact = self.root / 'artifact'; self.artifact.mkdir()
        self.plan_path = self.root / 'selection.json'
        self.origin = {'run_id': '123', 'commit': 'a' * 40, 'repository': 'example/tapas'}
        self.write('run-scope.json', json.dumps(self.origin))
        image = bytearray(64); image[56:60] = b'ARM\x64'; self.write('Image', image)
        self.write('config', '\n'.join('CONFIG_' + n + '=y' for n in
                   ('MODULES', 'MODVERSIONS', 'BASIC_MODVERSIONS', 'EXTENDED_MODVERSIONS')) + '\n')
        self.write('kernel.release', '6.18.32-test\n')
        self.kernel_rows = [('module_layout', 1, 'vmlinux', '', 'EXPORT_SYMBOL'),
                            ('core', 2, 'vmlinux', '', 'EXPORT_SYMBOL'),
                            ('shared', 99, 'unselected_gki_alternative', '', 'EXPORT_SYMBOL')]
        self.soc_rows = [('shared', 3, 'provider', '', 'EXPORT_SYMBOL')]
        self.payloads = {
            'soc/provider.ko': module_elf('provider', exports={'shared': {'crc': 3}}),
            'soc/consumer.ko': module_elf(versions={'module_layout': 1, 'core': 2, 'shared': 3},
                                        depends='provider')}
        self.plan = {'schema': 1, 'ack_commit': m.ACK, 'artifact_root': 'artifact',
                     'origin': dict(self.origin), 'module_archive': 'modules.tar.gz',
                     'kernel': {'image': 'Image', 'config': 'config', 'release': 'kernel.release',
                                'symvers': 'gki.symvers',
                                'vermagic': '6.18.32-test SMP modversions aarch64'},
                     'modules': [{'path': name, 'symvers': 'soc.symvers', 'owner': owner}
                                 for name, owner in [('soc/provider.ko', 'provider'),
                                                     ('soc/consumer.ko', 'consumer')]]}

    def write(self, name, data):
        path = self.artifact / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)

    def finalize(self, extra_member=None):
        for name, rows in [('gki.symvers', self.kernel_rows), ('soc.symvers', self.soc_rows)]:
            self.write(name, ''.join(f'0x{crc:08x}\t{symbol}\t{owner}\t{export}\t{namespace}\n'
                                     for symbol, crc, owner, namespace, export in rows))
        with tarfile.open(self.artifact / 'modules.tar.gz', 'w:gz') as archive:
            for name, blob in self.payloads.items():
                member = tarfile.TarInfo(name); member.size = len(blob)
                archive.addfile(member, io.BytesIO(blob))
            if extra_member:
                archive.addfile(extra_member)
        self.reindex()

    def reindex(self):
        index = ''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  '
                        + p.relative_to(self.artifact).as_posix() + '\n'
                        for p in sorted(self.artifact.rglob('*')) if p.is_file() and p.name != 'SHA256SUMS')
        self.write('SHA256SUMS', index)
        self.plan['artifact_index_sha256'] = hashlib.sha256(index.encode()).hexdigest()
        self.plan_path.write_text(json.dumps(self.plan))

    def result(self):
        self.finalize()
        return m.audit(self.plan_path)

    def codes(self, result):
        return {e['code'] for e in result['errors']}

    def test_explicit_provider_closes_imports_without_selecting_archived_alternative(self):
        self.payloads['gki/unselected_gki_alternative.ko'] = module_elf('unselected_gki_alternative',
                                                                    exports={'shared': {'crc': 99}})
        result = self.result()
        self.assertEqual(result['status'], 'passed')
        self.assertTrue(result['metadata_closure_verified'])
        self.assertEqual(result['unselected_archive_module_count'], 1)
        self.assertEqual(result['dependency_order'], ['provider', 'consumer'])
        check = next(c for c in result['crc_checks'] if c['symbol'] == 'shared')
        self.assertEqual(check['provider'], 'soc/provider.ko')
        for claim in ('module_load_verified', 'harmonyos7_abi_verified', 'physical_tapas_tested',
                      'all_drivers_verified', 'kernel_export_table_matched_to_Image_symbols'):
            self.assertIs(result[claim], False)

    def test_missing_selected_provider_does_not_use_unselected_symvers_row(self):
        self.plan['modules'] = self.plan['modules'][1:]
        result = self.result()
        self.assertIn('missing-or-conflicting-selected-provider', self.codes(result))
        self.assertIn('missing-declared-dependency', self.codes(result))

    def test_conflicting_selected_exports_and_duplicate_module_names_fail(self):
        self.payloads['soc/other.ko'] = module_elf('other', exports={'shared': {'crc': 3}})
        self.plan['modules'].append({'path': 'soc/other.ko', 'symvers': 'soc.symvers', 'owner': 'other'})
        self.soc_rows.append(('shared', 3, 'other', '', 'EXPORT_SYMBOL'))
        self.assertIn('conflicting-selected-exports', self.codes(self.result()))
        self.payloads['soc/other.ko'] = module_elf('provider')
        self.assertIn('duplicate-module-identity', self.codes(self.result()))

    def test_crc_and_export_metadata_mismatches_fail(self):
        self.payloads['soc/consumer.ko'] = module_elf(versions={'module_layout': 1, 'core': 2, 'shared': 4}, depends='provider')
        self.assertIn('crc-mismatch', self.codes(self.result()))
        self.soc_rows[0] = ('shared', 8, 'provider', '', 'EXPORT_SYMBOL')
        self.assertIn('export-metadata-mismatch', self.codes(self.result()))

    def test_basic_extended_conflict_and_missing_strong_version_rejected(self):
        bad = module_elf(basic_override={'module_layout': 1, 'core': 3})
        with self.assertRaisesRegex(ValueError, 'Basic and extended'):
            m.ElfModule(bad)
        self.payloads['soc/consumer.ko'] = module_elf(strong={'core', 'unversioned'})
        self.assertIn('missing-strong-version-metadata', self.codes(self.result()))

    def test_long_extended_names_are_not_truncated_and_weak_unresolved_is_explicit(self):
        name = 'long_' + 'x' * 70
        self.kernel_rows.append((name, 5, 'vmlinux', '', 'EXPORT_SYMBOL'))
        self.payloads['soc/consumer.ko'] = module_elf(versions={'module_layout': 1, 'core': 2, name: 5}, weak=['optional'])
        result = self.result()
        self.assertEqual(result['status'], 'passed')
        row = next(r for r in result['modules'] if r['name'] == 'consumer')
        self.assertEqual(row['unresolved_optional_weak'], ['optional'])
        self.payloads['soc/consumer.ko'] = module_elf(weak=['shared'])
        self.assertIn('unversioned-weak-selected-provider', self.codes(self.result()))

    def test_namespace_and_gpl_license_rules_use_actual_export_bytes(self):
        self.payloads['soc/provider.ko'] = module_elf('provider', exports={'shared': {'crc': 3, 'flags': 1, 'namespace': 'SPACE'}})
        self.soc_rows[0] = ('shared', 3, 'provider', 'SPACE', 'EXPORT_SYMBOL_GPL')
        self.payloads['soc/consumer.ko'] = module_elf(versions={'module_layout': 1, 'shared': 3}, depends='provider', license='Proprietary')
        codes = self.codes(self.result())
        self.assertIn('namespace-not-imported', codes)
        self.assertIn('gpl-only-import-with-incompatible-license', codes)
        self.payloads['soc/consumer.ko'] = module_elf(versions={'module_layout': 1, 'shared': 3}, depends='provider', namespaces=['SPACE'])
        self.assertEqual(self.result()['status'], 'passed')

    def test_unsupported_protected_exports_module_namespaces_and_softdeps_never_pass(self):
        for flags, namespace, softdep, expected in [
            (2, '', None, 'unsupported-protected-export-use'),
            (0, 'module:consumer*', None, 'unsupported-module-pattern-namespace'),
            (0, '', 'pre: other', 'unsupported-softdep')]:
            with self.subTest(expected=expected):
                self.payloads['soc/provider.ko'] = module_elf('provider', exports={'shared': {'crc': 3, 'flags': flags, 'namespace': namespace}}, softdep=softdep)
                self.soc_rows[0] = ('shared', 3, 'provider', namespace, 'EXPORT_SYMBOL')
                self.assertIn(expected, self.codes(self.result()))

    def test_dependency_metadata_and_cycles_fail(self):
        self.payloads['soc/consumer.ko'] = module_elf(versions={'module_layout': 1, 'shared': 3})
        self.assertIn('dependency-metadata-mismatch', self.codes(self.result()))
        self.payloads['soc/consumer.ko'] = module_elf(versions={'module_layout': 1, 'shared': 3}, depends='provider', exports={'reverse': {'crc': 4}})
        self.payloads['soc/provider.ko'] = module_elf('provider', versions={'module_layout': 1, 'reverse': 4}, depends='consumer', exports={'shared': {'crc': 3}})
        self.soc_rows.append(('reverse', 4, 'consumer', '', 'EXPORT_SYMBOL'))
        self.assertIn('dependency-cycle', self.codes(self.result()))

    def test_wrong_elf_architecture_type_extents_and_stripped_metadata_rejected(self):
        blob = module_elf()
        variants = [blob[:50]]
        for offset, value in [(4, 1), (5, 2), (16, 2), (18, 62), (58, 63)]:
            bad = bytearray(blob); bad[offset] = value; variants.append(bytes(bad))
        bad = bytearray(blob); struct.pack_into('<Q', bad, 40, len(blob) + 1); variants.append(bytes(bad))
        variants.append(blob.replace(b'.symtab\0', b'.nosymb\0'))
        for bad in variants:
            with self.subTest(prefix=bad[:20]), self.assertRaises(ValueError):
                m.ElfModule(bad)

    def test_archive_links_duplicates_and_traversal_rejected_without_extraction(self):
        for name, kind in [('../outside', tarfile.REGTYPE), ('soc/link.ko', tarfile.SYMTYPE),
                           ('soc/link.ko', tarfile.LNKTYPE), ('soc/provider.ko', tarfile.REGTYPE)]:
            extra = tarfile.TarInfo(name); extra.type = kind; extra.linkname = 'soc/provider.ko'
            self.finalize(extra)
            with self.subTest(name=name, kind=kind), self.assertRaises(ValueError):
                m.audit(self.plan_path)
            self.assertFalse((self.root / 'outside').exists())

    def test_tampering_origin_index_and_foreign_table_rejected(self):
        self.finalize()
        self.write('gki.symvers', 'changed')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            m.audit(self.plan_path)
        self.finalize()
        self.plan['origin']['run_id'] = '999'; self.plan_path.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError, 'Artifact origin'):
            m.audit(self.plan_path)
        self.plan['origin'] = dict(self.origin); self.plan['artifact_index_sha256'] = '0' * 64
        self.plan_path.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError, 'checksum-index'):
            m.audit(self.plan_path)
        self.finalize(); self.plan['modules'][0]['symvers'] = '../foreign.symvers'; self.plan_path.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError, 'Unsafe relative'):
            m.audit(self.plan_path)

    def test_symlinked_source_files_and_duplicate_json_keys_rejected(self):
        self.finalize(); table = self.artifact / 'gki.symvers'; contents = table.read_bytes()
        outside = self.root / 'outside'; outside.write_bytes(contents); table.unlink(); table.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'without symlink'):
            m.audit(self.plan_path)
        self.plan_path.write_text('{"schema":1,"schema":1}')
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON'):
            m.audit(self.plan_path)

    def test_duplicate_symvers_configuration_and_unsupported_kernel_profile_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate Module.symvers'):
            m.symvers(b'0x00000001\tx\tvmlinux\tEXPORT_SYMBOL\t\n' * 2)
        for config in ['CONFIG_MODULES=y\nCONFIG_MODULES=n\n', 'CONFIG_MODULES=y\n',
                       (self.artifact / 'config').read_text() + 'CONFIG_MODULE_SIG_FORCE=y\n']:
            self.write('config', config); self.finalize()
            with self.subTest(config=config), self.assertRaises(ValueError):
                m.audit(self.plan_path)

    def test_cli_is_read_only_and_returns_nonzero_for_failed_closure(self):
        self.plan['modules'] = self.plan['modules'][1:]; self.finalize()
        before = {p: p.read_bytes() for p in self.artifact.rglob('*') if p.is_file()}
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/module_abi.py'), str(self.plan_path)],
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)['status'], 'failed')
        self.assertEqual(before, {p: p.read_bytes() for p in self.artifact.rglob('*') if p.is_file()})


if __name__ == '__main__':
    unittest.main()
