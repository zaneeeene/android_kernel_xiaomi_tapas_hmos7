#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Audit explicit, same-artifact ARM64 module metadata; never load a module.

This deliberately supports the pinned ACK's basic+extended MODVERSIONS format
only. Passing this finite static audit is not general ABI, relocation, signature,
runtime, hardware or commercial HarmonyOS compatibility evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import tarfile

ACK = 'ff4a6c3bb0f471a9dd186293a47b62c83829b97d'
MAX_FILE = 256 << 20
MAX_TABLE = 32 << 20
MAX_ARCHIVE = 2 << 30
MAX_EXPANDED_ARCHIVE = 4 << 30
MAX_MODULES = 1024
GPL_LICENSES = {'GPL', 'GPL v2', 'GPL and additional rights', 'Dual BSD/GPL',
                'Dual MIT/GPL', 'Dual MPL/GPL'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def safe_name(name):
    if (not isinstance(name, str) or not name or name.startswith('/') or '\\' in name
            or '\0' in name or any(p in ('', '.', '..') for p in name.split('/'))):
        raise ValueError('Unsafe relative path: ' + repr(name))
    return name


def read_regular(path, limit=MAX_FILE):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_file():
        raise ValueError('Require a regular file without symlink components: ' + str(path))
    if path.stat().st_size > limit:
        raise ValueError('Input exceeds byte limit: ' + str(path))
    data = path.read_bytes()
    if len(data) > limit:
        raise ValueError('Input changed beyond byte limit: ' + str(path))
    return data


def json_unique(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON key: ' + key)
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs)


def cstring(data, offset):
    if not 0 <= offset < len(data):
        raise ValueError('String offset is outside its section')
    end = data.find(b'\0', offset)
    if end < 0 or end - offset > 65535:
        raise ValueError('Missing or excessive string terminator')
    return data[offset:end].decode('ascii')


def module_name(name):
    return name.replace('-', '_')


def config_values(data):
    result = {}
    for line in data.decode('ascii').splitlines():
        disabled = re.fullmatch(r'# (CONFIG_[A-Za-z0-9_]+) is not set', line)
        assignment = re.fullmatch(r'(CONFIG_[A-Za-z0-9_]+)=(y|m|n|0x[0-9a-fA-F]+|-?[0-9]+|"(?:[^"\\]|\\.)*")', line)
        if disabled:
            name, value = disabled[1], 'n'
        elif assignment:
            name, value = assignment.groups()
        elif not line or line.startswith('#'):
            continue
        else:
            raise ValueError('Unsupported kernel configuration line')
        if name in result:
            raise ValueError('Duplicate kernel configuration symbol: ' + name)
        result[name] = value
    return result


class ElfModule:
    """Bounded ELF metadata decoder, not an instruction/relocation interpreter."""
    def __init__(self, blob):
        if (len(blob) < 64 or len(blob) > MAX_FILE or blob[:7] != b'\x7fELF\x02\x01\x01'
                or struct.unpack_from('<HHI', blob, 16) != (1, 183, 1)):
            raise ValueError('Require ELF64 little-endian AArch64 ET_REL')
        offset = struct.unpack_from('<Q', blob, 40)[0]
        size, count, names_index = struct.unpack_from('<HHH', blob, 58)
        if (struct.unpack_from('<H', blob, 52)[0] != 64 or size != 64
                or not 0 < count <= 8192 or names_index >= count or offset + count * 64 > len(blob)):
            raise ValueError('Unsupported or invalid ELF section table')
        self.blob = blob
        self.sections = [struct.unpack_from('<IIQQQQIIQQ', blob, offset + 64 * i)
                         for i in range(count)]
        for section in self.sections:
            if section[1] != 8 and section[4] + section[5] > len(blob):
                raise ValueError('ELF section exceeds file extent')
        if self.sections[names_index][1] != 3:
            raise ValueError('Invalid ELF section-name table')
        names = self.data(self.sections[names_index])
        self.by_name = {}
        for section in self.sections:
            name = cstring(names, section[0])
            if name in self.by_name:
                raise ValueError('Duplicate ELF section name: ' + name)
            self.by_name[name] = section
        self.info = {}
        raw = self.section('.modinfo')
        if not raw.endswith(b'\0'):
            raise ValueError('Unterminated module metadata')
        for item in raw.split(b'\0'):
            if not item:
                continue
            key, sep, value = item.partition(b'=')
            if not sep:
                raise ValueError('Invalid module metadata entry')
            self.info.setdefault(key.decode('ascii'), []).append(value.decode('ascii'))
        self.name = self.single('name')
        if not re.fullmatch(r'[A-Za-z0-9_]+', self.name):
            raise ValueError('Unsupported module name')
        self.vermagic = self.single('vermagic')
        self.licenses = self.info.get('license', [])
        if not self.licenses or any(not value for value in self.licenses):
            raise ValueError('Missing module license metadata')
        self.depends = self.single('depends').split(',') if self.single('depends') else []
        if (any(not re.fullmatch(r'[A-Za-z0-9_-]+', name) for name in self.depends)
                or len(set(map(module_name, self.depends))) != len(self.depends)):
            raise ValueError('Malformed or duplicate module dependency')
        self.symbols = {}
        self.strong, self.weak, self.defined = set(), set(), set()
        table = self.by_name.get('.symtab')
        if (table is None or table[1] != 2 or table[9] != 24 or table[5] % 24
                or table[6] >= count or self.sections[table[6]][1] != 3):
            raise ValueError('Require a valid unstripped ELF symbol table')
        strings = self.data(self.sections[table[6]])
        for name_offset, info, other, index, value, extent in struct.iter_unpack('<IBBHQQ', self.data(table)):
            if not name_offset:
                continue
            name = cstring(strings, name_offset)
            if index == 0xffff or (index >= count and index < 0xff00):
                raise ValueError('Unsupported extended or invalid symbol section index')
            self.symbols.setdefault(name, []).append((info, index, value, extent))
            binding = info >> 4
            if index == 0:
                if binding == 1:
                    self.strong.add(name)
                elif binding == 2:
                    self.weak.add(name)
                elif binding != 0:
                    raise ValueError('Unsupported undefined-symbol binding')
            elif binding in (1, 2):
                self.defined.add(name)
        self.versions = self.read_versions()
        self.exports = {}
        for label in self.symbols:
            if not label.startswith('__ksymtab_'):
                continue
            name = label[len('__ksymtab_'):]
            self.symbol_data(label, 12, '__ksymtab')
            if name not in self.defined:
                raise ValueError('Export has no global/weak ELF definition: ' + name)
            crc = struct.unpack('<I', self.symbol_data('__crc_' + name, 4, '__kcrctab'))[0]
            flags = self.symbol_data('__flags_' + name, 1, '__kflagstab')[0]
            if flags & ~3:
                raise ValueError('Unsupported export flags: ' + name)
            ns = self.symbol_string('__kstrtabns_' + name, '__ksymtab_strings')
            if self.symbol_string('__kstrtab_' + name, '__ksymtab_strings') != name:
                raise ValueError('Export name label disagrees with actual string')
            self.exports[name] = {'crc': crc, 'namespace': ns,
                                  'export': 'EXPORT_SYMBOL_GPL' if flags & 1 else 'EXPORT_SYMBOL',
                                  'protected': bool(flags & 2)}

    def single(self, name):
        values = self.info.get(name, [])
        if len(values) != 1:
            raise ValueError('Require exactly one module metadata field: ' + name)
        return values[0]

    def data(self, section):
        if section[1] == 8 or section[2] & 0x800 or section[5] > MAX_TABLE:
            raise ValueError('Unsupported NOBITS/compressed or excessive metadata section')
        return self.blob[section[4]:section[4] + section[5]]

    def section(self, name):
        if name not in self.by_name:
            raise ValueError('Missing ELF section: ' + name)
        return self.data(self.by_name[name])

    def symbol_location(self, name, section_name):
        rows = self.symbols.get(name, [])
        if len(rows) != 1:
            raise ValueError('Missing or ambiguous metadata symbol: ' + name)
        _, index, value, _ = rows[0]
        if index == 0 or index >= len(self.sections) or self.sections[index] != self.by_name.get(section_name):
            raise ValueError('Unexpected metadata-symbol section: ' + name)
        return self.data(self.sections[index]), value

    def symbol_data(self, name, length, section_name):
        data, offset = self.symbol_location(name, section_name)
        if offset + length > len(data):
            raise ValueError('Metadata symbol exceeds section: ' + name)
        return data[offset:offset + length]

    def symbol_string(self, name, section_name):
        data, offset = self.symbol_location(name, section_name)
        return cstring(data, offset)

    def read_versions(self):
        basic_raw = self.section('__versions')
        crcs = self.section('__version_ext_crcs')
        names = self.section('__version_ext_names')
        if len(basic_raw) % 64 or len(crcs) % 4 or not crcs:
            raise ValueError('Malformed or empty MODVERSIONS metadata')
        basic, extended = {}, {}
        for offset in range(0, len(basic_raw), 64):
            crc = struct.unpack_from('<Q', basic_raw, offset)[0]
            field = basic_raw[offset + 8:offset + 64]
            name = cstring(field, 0)
            if not name or name in basic or crc > 0xffffffff or any(field[len(name) + 1:]):
                raise ValueError('Invalid or duplicate basic-version record')
            basic[name] = crc
        offset = 0
        for (crc,) in struct.iter_unpack('<I', crcs):
            name = cstring(names, offset)
            offset += len(name) + 1
            if not name or name in extended:
                raise ValueError('Invalid or duplicate extended-version record')
            extended[name] = crc
        if any(names[offset:]) or len(names) - offset > 8:
            raise ValueError('Unexpected trailing extended-version names')
        if basic != {name: crc for name, crc in extended.items() if len(name) < 56}:
            raise ValueError('Basic and extended version metadata disagree')
        return extended

    def discard_source_tables(self):
        """Audit keeps decoded facts/hashes, not every selected module's blob."""
        self.blob = b''
        self.sections = []
        self.by_name = {}
        self.symbols = {}


def symvers(data):
    rows = {}
    for number, line in enumerate(data.decode('ascii').splitlines(), 1):
        fields = line.split('\t')
        if (len(fields) != 5 or not re.fullmatch(r'0x[0-9a-fA-F]{8}', fields[0])
                or not fields[1] or not fields[2]
                or fields[3] not in ('EXPORT_SYMBOL', 'EXPORT_SYMBOL_GPL')):
            raise ValueError('Unsupported Module.symvers row ' + str(number))
        crc, name, owner, export, namespace = fields
        key = (owner, name)
        if key in rows:
            raise ValueError('Duplicate Module.symvers owner/symbol: ' + name)
        rows[key] = {'crc': int(crc, 16), 'namespace': namespace, 'export': export}
    return rows


def audit(manifest_path):
    manifest_path = Path(manifest_path).absolute()
    manifest_bytes = read_regular(manifest_path, MAX_TABLE)
    plan = json_unique(manifest_bytes)
    if plan.get('schema') != 1 or plan.get('ack_commit') != ACK:
        raise ValueError('Require schema 1 and the exact supported ACK revision')
    root = Path(plan['artifact_root'])
    if not root.is_absolute():
        root = manifest_path.parent / root
    root = root.absolute()
    if any(p.is_symlink() for p in (root, *root.parents)) or not root.is_dir():
        raise ValueError('Artifact root must be a directory without symlink components')
    index_bytes = read_regular(root / 'SHA256SUMS', MAX_TABLE)
    if sha(index_bytes) != plan['artifact_index_sha256']:
        raise ValueError('Artifact checksum-index identity differs from explicit plan')
    index = {}
    for line in index_bytes.decode('utf-8').splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})  (.+)', line)
        if not match:
            raise ValueError('Malformed artifact checksum index')
        checksum, name = match.groups()
        safe_name(name)
        if name == 'SHA256SUMS' or name in index:
            raise ValueError('Duplicate/reserved artifact checksum path')
        index[name] = checksum
    if not index:
        raise ValueError('Empty artifact checksum index')
    inputs = {}

    def get(name, limit=MAX_TABLE):
        safe_name(name)
        if name not in index:
            raise ValueError('Input absent from artifact checksum index: ' + name)
        data = read_regular(root / name, limit)
        observed = sha(data)
        if observed != index[name]:
            raise ValueError('Artifact checksum mismatch: ' + name)
        inputs[name] = {'bytes': len(data), 'sha256': observed}
        return data

    origin = json_unique(get('run-scope.json'))
    expected = plan['origin']
    if (not isinstance(expected, dict) or set(expected) != {'run_id', 'commit', 'repository'}
            or not all(origin.get(key) == value for key, value in expected.items())
            or not re.fullmatch(r'[1-9][0-9]*', str(expected['run_id']))
            or not re.fullmatch(r'[0-9a-f]{40}', expected['commit'])
            or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', expected['repository'])):
        raise ValueError('Artifact origin differs from the explicitly selected run/commit/repository')
    kernel = plan['kernel']
    image = get(kernel['image'], MAX_FILE)
    if len(image) < 64 or image[56:60] != b'ARM\x64':
        raise ValueError('Kernel input is not an ARM64 Image')
    configuration = config_values(get(kernel['config']))
    for symbol in ('MODULES', 'MODVERSIONS', 'BASIC_MODVERSIONS', 'EXTENDED_MODVERSIONS'):
        if configuration.get('CONFIG_' + symbol) != 'y':
            raise ValueError('Unsupported configuration; require CONFIG_' + symbol + '=y')
    if (configuration.get('CONFIG_MODULE_SIG_PROTECT_LIST', '""') != '""'
            or configuration.get('CONFIG_MODULE_SIG_FORCE') == 'y'):
        raise ValueError('Unsupported forced signature or protected-export kernel configuration')
    release = get(kernel['release']).decode('ascii').strip()
    vermagic = kernel['vermagic']
    if not release or not isinstance(vermagic, str) or not vermagic.startswith(release + ' '):
        raise ValueError('Explicit expected vermagic does not match kernel release')
    kernel_table_name = safe_name(kernel['symvers'])
    tables = {kernel_table_name: symvers(get(kernel_table_name))}
    selections = plan['modules']
    if not isinstance(selections, list) or not 0 < len(selections) <= MAX_MODULES:
        raise ValueError('Require a nonempty bounded explicit module selection')
    selected = {}
    owners = set()
    for item in selections:
        if set(item) != {'path', 'symvers', 'owner'}:
            raise ValueError('Each module must explicitly select path, symvers and owner')
        name = safe_name(item['path'])
        table = safe_name(item['symvers'])
        owner = item['owner']
        if (not name.endswith('.ko') or name in selected or not isinstance(owner, str)
                or not owner or owner == 'vmlinux' or (table, owner) in owners):
            raise ValueError('Duplicate or invalid selected module/provider')
        selected[name] = dict(item)
        owners.add((table, owner))
        if table not in tables:
            tables[table] = symvers(get(table))
    archive_name = safe_name(plan['module_archive'])
    # Stream the compressed archive; no archive member is ever extracted.
    archive_path = root / archive_name
    if archive_name not in index:
        raise ValueError('Module archive absent from artifact checksum index')
    if any(p.is_symlink() for p in (archive_path, *archive_path.parents)) or not archive_path.is_file():
        raise ValueError('Module archive must be a regular nonsymlink file')
    before = archive_path.stat()
    if before.st_size > MAX_ARCHIVE:
        raise ValueError('Module archive exceeds byte limit')
    with archive_path.open('rb') as stream:
        observed = hashlib.file_digest(stream, 'sha256').hexdigest()
        if observed != index[archive_name]:
            raise ValueError('Module archive checksum mismatch')
        stream.seek(0)
        seen = set()
        expanded_bytes = 0
        with tarfile.open(fileobj=stream, mode='r|gz') as archive:
            for member in archive:
                name = safe_name(member.name)
                if (name in seen or not name.endswith('.ko') or not member.isfile()
                        or not 64 <= member.size <= MAX_FILE):
                    raise ValueError('Unsafe/duplicate/unsupported module archive member: ' + name)
                seen.add(name)
                expanded_bytes += member.size
                if expanded_bytes > MAX_EXPANDED_ARCHIVE:
                    raise ValueError('Module archive exceeds expanded byte limit')
                if len(seen) > 16384:
                    raise ValueError('Module archive exceeds member limit')
                if name in selected:
                    blob = archive.extractfile(member).read(MAX_FILE + 1)
                    if len(blob) != member.size:
                        raise ValueError('Incomplete module archive member')
                    selected[name]['elf'] = ElfModule(blob)
                    selected[name]['elf'].discard_source_tables()
                    selected[name]['sha256'] = sha(blob)
                    selected[name]['bytes'] = len(blob)
    after = archive_path.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
        raise ValueError('Artifact changed during archive inspection')
    inputs[archive_name] = {'bytes': before.st_size, 'sha256': observed}
    if any('elf' not in item for item in selected.values()):
        raise ValueError('Explicitly selected module is absent from this artifact archive')
    errors, checks, modules = [], [], []

    def error(code, **details):
        errors.append({'code': code, **details})

    providers = {}
    for (owner, name), row in tables[kernel_table_name].items():
        if owner == 'vmlinux':
            providers[name] = [dict(row, provider='vmlinux', module_name=None, protected=False)]
    if 'module_layout' not in providers:
        raise ValueError('Selected kernel table lacks vmlinux module_layout export')
    identities = {}
    for path, item in selected.items():
        elf = item['elf']
        if elf.name in identities:
            error('duplicate-module-identity', module=path, other=identities[elf.name], name=elf.name)
        identities[elf.name] = path
        if module_name(item['owner'].split('/')[-1]) != elf.name or module_name(Path(path).stem) != elf.name:
            error('module-owner-name-mismatch', module=path, name=elf.name, owner=item['owner'])
        if elf.vermagic != vermagic:
            error('vermagic-mismatch', module=path, observed=elf.vermagic, expected=vermagic)
        if elf.info.get('softdep'):
            error('unsupported-softdep', module=path, values=elf.info['softdep'])
        if any(ns.startswith('module:') for ns in elf.info.get('import_ns', [])):
            error('invalid-explicit-module-namespace-import', module=path)
        rows = {name: row for (owner, name), row in tables[item['symvers']].items() if owner == item['owner']}
        if set(rows) != set(elf.exports):
            error('export-inventory-mismatch', module=path,
                  table_only=sorted(rows.keys() - elf.exports.keys()),
                  elf_only=sorted(elf.exports.keys() - rows.keys()))
        for name, exported in elf.exports.items():
            actual = {key: exported[key] for key in ('crc', 'export', 'namespace')}
            if rows.get(name) != actual:
                error('export-metadata-mismatch', module=path, symbol=name)
            providers.setdefault(name, []).append(dict(exported, provider=path, module_name=elf.name))
    for name, rows in providers.items():
        if len(rows) != 1:
            error('conflicting-selected-exports', symbol=name, providers=[r['provider'] for r in rows])
    graph = {}
    for path, item in selected.items():
        elf = item['elf']
        dependencies = set()
        missing = sorted((elf.strong | {'module_layout'}) - elf.versions.keys())
        for name in missing:
            error('missing-strong-version-metadata', module=path, symbol=name)
        for name in sorted((elf.weak - elf.versions.keys()) & providers.keys()):
            error('unversioned-weak-selected-provider', module=path, symbol=name)
        for name, crc in elf.versions.items():
            candidates = providers.get(name, [])
            if len(candidates) != 1:
                error('missing-or-conflicting-selected-provider', module=path, symbol=name)
                continue
            provider = candidates[0]
            check = {'module': path, 'symbol': name, 'import_crc': f'{crc:08x}',
                     'provider': provider['provider'], 'provider_crc': f'{provider["crc"]:08x}',
                     'crc_matches': crc == provider['crc']}
            checks.append(check)
            if not check['crc_matches']:
                error('crc-mismatch', **check)
            if provider['provider'] == path:
                error('self-provided-import', module=path, symbol=name)
            if provider['module_name']:
                dependencies.add(provider['module_name'])
            namespace = provider['namespace']
            if namespace.startswith('module:'):
                error('unsupported-module-pattern-namespace', module=path, symbol=name, namespace=namespace)
            elif namespace and namespace not in elf.info.get('import_ns', []):
                error('namespace-not-imported', module=path, symbol=name, namespace=namespace)
            if provider['export'] == 'EXPORT_SYMBOL_GPL' and not all(v in GPL_LICENSES for v in elf.licenses):
                error('gpl-only-import-with-incompatible-license', module=path, symbol=name)
            if provider['protected']:
                error('unsupported-protected-export-use', module=path, symbol=name)
        for dependency in set(map(module_name, elf.depends)):
            if dependency not in identities:
                error('missing-declared-dependency', module=path, dependency=dependency)
        if dependencies != set(map(module_name, elf.depends)):
            error('dependency-metadata-mismatch', module=path, resolved=sorted(dependencies), declared=elf.depends)
        graph[elf.name] = dependencies
        modules.append({key: item[key] for key in ('path', 'symvers', 'owner', 'sha256', 'bytes')} | {
            'name': elf.name, 'vermagic': elf.vermagic, 'licenses': elf.licenses,
            'strong_undefined': len(elf.strong), 'weak_undefined': len(elf.weak),
            'unresolved_optional_weak': sorted(elf.weak - providers.keys() - elf.versions.keys()),
            'version_records': len(elf.versions), 'exports': len(elf.exports), 'depends': elf.depends})
    order, visiting, visited = [], set(), set()

    def visit(name):
        if name in visiting:
            error('dependency-cycle', name=name)
            return
        if name in visited or name not in graph:
            return
        visiting.add(name)
        for dependency in sorted(graph[name]):
            visit(dependency)
        visiting.remove(name)
        visited.add(name)
        order.append(name)
    for name in sorted(graph):
        visit(name)
    return {'schema': 1, 'scope': 'explicit-same-artifact-module-static-metadata-closure',
            'status': 'passed' if not errors else 'failed', 'metadata_closure_verified': not errors,
            'manifest_sha256': sha(manifest_bytes), 'artifact_root': str(root), 'origin': expected,
            'artifact_index_sha256': sha(index_bytes), 'ack_commit': ACK,
            'inputs_verified': inputs, 'modules': modules, 'crc_checks': checks, 'errors': errors,
            'unselected_archive_module_count': len(seen) - len(selected),
            'archive_member_bytes': expanded_bytes,
            'selected_export_count': len(providers),
            'dependency_order': order if not errors else None,
            'artifact_origin_independently_authenticated': False,
            'kernel_export_table_matched_to_Image_symbols': False,
            'relocations_verified': False, 'signatures_verified': False, 'module_load_verified': False,
            'harmonyos7_abi_verified': False, 'physical_tapas_tested': False,
            'all_drivers_verified': False,
            'limitations': ['Origin and kernel-table pairing are checksum-bound caller selections, not authenticated build causality.',
                            'Requires quiescent artifact inputs; not an atomic snapshot of concurrent writes.',
                            'Module export labels/CRC/flags/namespace bytes are checked; relocation targets and executable behavior are not.',
                            'Unresolved weak imports without version metadata are optional; strong imports and every retained version record require closure.',
                            'Softdeps, module-pattern namespaces and protected-export uses are unsupported and cannot pass.',
                            'Passing covers only explicitly selected modules and does not establish a complete Tapas load set.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', help='Explicit JSON artifact/provider/load-set selection')
    args = parser.parse_args()
    try:
        result = audit(args.manifest)
    except (ValueError, KeyError, TypeError, UnicodeError, OSError, struct.error, tarfile.TarError) as exc:
        print(json.dumps({'schema': 1, 'status': 'rejected', 'metadata_closure_verified': False,
                          'error': str(exc), 'module_load_verified': False,
                          'harmonyos7_abi_verified': False, 'physical_tapas_tested': False}, indent=2))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result['status'] == 'passed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
