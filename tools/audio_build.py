#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build only pinned Khaje/Bengal audio against an already compiled GKI/SoC.

This is a compiler-diagnostic/port route, not a completed audio port. It never
runs the generic techpack compatibility wrapper or accepts partial coverage.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / 'kernel/sm6225'
PORT_SPEC = ROOT / 'patches/audio'
ACK = 'ff4a6c3bb0f471a9dd186293a47b62c83829b97d'
OPLUS = 'c984ff8cfa146433289d8a3f26bd10bdc4192cf8'
INTEGRATION_COMMIT = '1f827a7e2a48521534a1e8eccf115a56d91b0246'
AUDIO = 'vendor/qcom/opensource/audio-kernel'
CLANG_REVISION = '4a7d0a5e443c27d8f68fbd46abfab464e1355a69'
CLANG = 'prebuilts/clang/host/linux-x86/clang-r584948c/bin'
GATE = 'qualcomm-bengal-audio-source-compile-1'
# Exact stock outputs and the actually selected Bengal branch, rather than the
# first matching output declaration (many descriptors declare it per chipset).
REQUIRED = {
    'q6_notifier_dlkm.ko': ('dsp/Kbuild', 'MSM_QDSP6_NOTIFIER'),
    'spf_core_dlkm.ko': ('dsp/Kbuild', 'SPF_CORE'),
    'audpkt_ion_dlkm.ko': ('dsp/Kbuild', 'AUDIO_PKT_ION'),
    'gpr_dlkm.ko': ('ipc/Kbuild', 'MSM_QDSP6_GPR_RPMSG'),
    'audio_pkt_dlkm.ko': ('ipc/Kbuild', 'AUDIO_PKT'),
    'q6_dlkm.ko': ('dsp/Kbuild', 'SND_SOC_MSM_QDSP6V2_INTF'),
    'adsp_loader_dlkm.ko': ('dsp/Kbuild', 'MSM_ADSP_LOADER'),
    'audio_prm_dlkm.ko': ('dsp/Kbuild', 'AUDIO_PRM'),
    'q6_pdr_dlkm.ko': ('dsp/Kbuild', 'MSM_QDSP6_PDR'),
    'pinctrl_lpi_dlkm.ko': ('soc/Kbuild', 'PINCTRL_LPI'),
    'swr_dlkm.ko': ('soc/Kbuild', 'SOUNDWIRE'),
    'swr_ctrl_dlkm.ko': ('soc/Kbuild', 'SOUNDWIRE_MSTR_CTRL'),
    'snd_event_dlkm.ko': ('soc/Kbuild', 'SND_EVENT'),
    'wcd_core_dlkm.ko': ('asoc/codecs/Kbuild', 'WCD9XXX_CODEC_CORE_V2'),
    'mbhc_dlkm.ko': ('asoc/codecs/Kbuild', 'SND_SOC_WCD_MBHC'),
    'wcd9xxx_dlkm.ko': ('asoc/codecs/Kbuild', 'SND_SOC_WCD9XXX_V2'),
    'stub_dlkm.ko': ('asoc/codecs/Kbuild', 'SND_SOC_MSM_STUB'),
    'machine_dlkm.ko': ('asoc/Kbuild', 'SND_SOC_BENGAL'),
    'bolero_cdc_dlkm.ko': ('asoc/codecs/bolero/Kbuild', 'SND_SOC_BOLERO'),
    'va_macro_dlkm.ko': ('asoc/codecs/bolero/Kbuild', 'VA_MACRO'),
    'tx_macro_dlkm.ko': ('asoc/codecs/bolero/Kbuild', 'TX_MACRO'),
    'rx_macro_dlkm.ko': ('asoc/codecs/bolero/Kbuild', 'RX_MACRO'),
    'wsa881x_analog_dlkm.ko': ('asoc/codecs/Kbuild', 'SND_SOC_WSA881X_ANALOG'),
    'wcd937x_dlkm.ko': ('asoc/codecs/wcd937x/Kbuild', 'SND_SOC_WCD937X'),
    'wcd937x_slave_dlkm.ko': ('asoc/codecs/wcd937x/Kbuild', 'SND_SOC_WCD937X_SLAVE'),
}
PINNED_CONFIG = {
    'config/bengalauto.conf': '998175db168c089537573ce9358cf4414143b851d7a52743bcb36295b591edd0',
    'config/bengalautoconf.h': '97270320b119411f69fdd6f84ef5199418669855cba183398ec4284a8eeb309d',
}
# This OEM-only link leaves the Qualcomm subtree. It is recorded and omitted,
# never followed or materialized; the four scope edits below remove its build
# and configuration consumers. No other link or gitlink is accepted.
EXCLUDED_SOURCE_LINKS = {
    'oplus': {
        'mode': '120000', 'type': 'blob',
        'git_blob': '7376bd1c65c0da378ef8caacbbafdc093fa05a13',
        'bytes': 27, 'target': '../../../oplus/kernel/audio',
        'reason': 'OPlus device extensions excluded by the four exact scope edits',
    },
}
# These are the four exact OEM-scope exclusions already carried by the pinned
# integration. No generic compatibility functions or API-success stubs follow.
SCOPE_EDITS = (
    ('Kbuild', '#Add for oplus audio extends driver\nobj-y += oplus/\n#endif /* OPLUS_ARCH_EXTENDS */\n',
     '# OPlus device extensions are outside the Tapas Qualcomm audio scope.\n'),
    ('asoc/Kbuild', '#ifdef OPLUS_ARCH_EXTENDS\n#Add for audio extend driver\n'
     '\t\t-include $(AUDIO_ROOT)/oplus/config/oplusbengalauto.conf\n\t\texport\n'
     '\t\tINCS    +=  -include $(AUDIO_ROOT)/oplus/config/oplusbengalautoconf.h\n'
     '#endif /* OPLUS_ARCH_EXTENDS */\n', '# OPlus device extensions omitted for Tapas.\n'),
    ('config/bengalautoconf.h', '#define OPLUS_ARCH_EXTENDS 1\n/* add for HS_G */\n'
     '#define CONFIG_OPLUS_HS_G_DET 1\n', '/* OPlus device extensions omitted for Tapas. */\n'),
    ('include/asoc/wcd-mbhc-v2.h', '#ifndef OPLUS_ARCH_EXTENDS\n/* Add for OPLUS MACRO */\n'
     '#define OPLUS_ARCH_EXTENDS\n#endif /* OPLUS_ARCH_EXTENDS */\n',
     '/* OPlus device extensions omitted for Tapas. */\n'),
)
UNRESOLVED = {
    'SOC_SINGLE_MULTI_EXT': 'Generic wrapper drops xcount; requires a real multi-value mixer port.',
    'soc_multi_mixer_control': 'VA/TX/WCD937x use downstream mixer layout; no layout alias is injected.',
    'iommu_present': 'No always-true IOMMU presence replacement is injected.',
    'of_modalias_node': 'SoundWire modalias semantics need review; generic wrapper is not injected.',
    'hyp_assign_phys': 'DSP memory ownership requires the real SCM transfer contract.',
    '.mask_writeonly': 'WCD937x interrupt/regmap behavior is not removed to compile.',
    '.type_base': 'Regmap interrupt type-base behavior requires a real API port.',
}


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def git(path, *args):
    return subprocess.run(['git', '-C', str(path), *args], check=True,
                          capture_output=True).stdout


def config(text, make_fragment=False):
    """Parse data, never source/eval a shell or Make configuration fragment."""
    result = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('//'):
            continue
        disabled = re.fullmatch(r'# (CONFIG_[A-Za-z0-9_]+) is not set', line)
        if disabled:
            name, value = disabled[1], 'n'
        elif line.startswith('#'):
            continue
        else:
            match = re.fullmatch(r'(?:export\s+)?(CONFIG_[A-Za-z0-9_]+)=(y|m|n|0x[0-9a-fA-F]+|-?[0-9]+|"(?:[^"\\\n]|\\.)*")', line)
            if not match or (not make_fragment and line.startswith('export ')):
                raise ValueError(f'Invalid configuration data at line {number}: {line}')
            name, value = match[1], match[2]
        if name in result:
            raise ValueError('Duplicate configuration assignment: ' + name)
        result[name] = value
    return result


def verify_selection(source):
    source = Path(source)
    for path, expected in PINNED_CONFIG.items():
        if digest(source / path) != expected:
            raise ValueError('Pinned Bengal configuration drift: ' + path)
    selected = config((source / 'config/bengalauto.conf').read_text(), True)
    macros = set(re.findall(r'^#define (CONFIG_\w+) 1$',
                            (source / 'config/bengalautoconf.h').read_text(), re.M))
    for name, (descriptor, option) in REQUIRED.items():
        key = 'CONFIG_' + option
        declaration = 'obj-$(' + key + ') += ' + name.removesuffix('.ko') + '.o'
        if (selected.get(key) != 'm' or key not in macros
                or declaration not in (source / descriptor).read_text().splitlines()):
            raise ValueError('Bengal does not select the exact module declaration: ' + name)
    # Each required descriptor must select Bengal for external Khaje builds.
    for descriptor in {item[0] for item in REQUIRED.values()}:
        text = (source / descriptor).read_text()
        if not re.search(r'ifeq\s*\(\$\(CONFIG_ARCH_KHAJE\), y\)\s*'
                         r'include \$\(AUDIO_ROOT\)/config/bengalauto.conf', text):
            raise ValueError('Khaje/Bengal branch changed: ' + descriptor)
    return selected


def export_source(repository, destination, revision=OPLUS, subtree=AUDIO):
    """Export immutable Git blobs, ignoring previously adapted working files."""
    destination = Path(destination)
    if destination.exists():
        raise ValueError('Audio source destination must be fresh')
    head = git(repository, 'rev-parse', 'HEAD').decode().strip()
    if head != revision:
        raise ValueError('Audio source checkout is not the pinned OPlus commit')
    tree = git(repository, 'rev-parse', revision + ':' + subtree).decode().strip()
    entries = git(repository, 'ls-tree', '-r', '-z', revision + ':' + subtree)
    expected = {}
    excluded = {}
    for entry in entries.split(b'\0'):
        if not entry:
            continue
        meta, raw_path = entry.split(b'\t', 1)
        mode, kind, oid = meta.decode().split()
        name = raw_path.decode('utf-8')
        if (not name or '\\' in name or '\0' in name
                or any(part in ('', '.', '..') for part in name.split('/'))
                or name in expected or name in excluded):
            raise ValueError('Unsupported/unsafe audio Git entry: ' + name)
        omission = EXCLUDED_SOURCE_LINKS.get(name) if revision == OPLUS and subtree == AUDIO else None
        if omission is not None:
            if (mode, kind, oid) != (omission['mode'], omission['type'], omission['git_blob']):
                raise ValueError('Pinned excluded audio link changed: ' + name)
            data = git(repository, 'cat-file', 'blob', oid)
            actual = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
            if (len(data) != omission['bytes'] or data != omission['target'].encode('utf-8')
                    or actual != oid):
                raise ValueError('Pinned excluded audio link payload changed: ' + name)
            excluded[name] = {'path': name, **omission, 'payload_sha256': hashlib.sha256(data).hexdigest()}
            continue
        if mode not in ('100644', '100755') or kind != 'blob':
            raise ValueError('Unsupported/unsafe audio Git entry: ' + name)
        expected[name] = (mode, oid)
    if not expected:
        raise ValueError('Pinned audio subtree is empty')
    if revision == OPLUS and subtree == AUDIO and excluded.keys() != EXCLUDED_SOURCE_LINKS.keys():
        raise ValueError('Missing pinned excluded audio link')
    archive = destination.parent / 'source.tar'
    with archive.open('wb') as output:
        subprocess.run(['git', '-C', str(repository), 'archive', '--format=tar',
                        revision + ':' + subtree], stdout=output, check=True)
    destination.mkdir()
    seen = set()
    directories = {'/'.join(name.split('/')[:index]) for name in (*expected, *excluded)
                   for index in range(1, len(name.split('/')))}
    seen_entries = set()
    with tarfile.open(archive, 'r:') as stream:
        for member in stream:
            name = member.name.removesuffix('/') if member.isdir() else member.name
            if name in seen_entries:
                raise ValueError('Unsupported/duplicate audio archive entry: ' + name)
            seen_entries.add(name)
            if member.isdir():
                if name not in directories:
                    raise ValueError('Unexpected audio archive directory: ' + name)
                continue
            if name in excluded:
                if not member.issym() or member.linkname != excluded[name]['target'] or member.size != 0:
                    raise ValueError('Pinned excluded audio archive link changed: ' + name)
                seen.add(name)
                continue
            if not member.isfile() or name not in expected or name in seen:
                raise ValueError('Unsupported/duplicate audio archive entry: ' + name)
            data = stream.extractfile(member).read()
            mode, oid = expected[name]
            actual = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
            if actual != oid:
                raise ValueError('Exported audio Git blob mismatch: ' + name)
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o755 if mode == '100755' else 0o644)
            seen.add(name)
    if seen != expected.keys() | excluded.keys():
        raise ValueError('Incomplete pinned audio export')
    return {'commit': head, 'subtree': subtree, 'git_tree': tree,
            'archive_sha256': digest(archive), 'files': inventory(destination),
            'excluded_entries': [excluded[name] for name in sorted(excluded)]}


def inventory(root):
    result = {}
    for path in sorted(Path(root).rglob('*')):
        if path.is_symlink():
            raise ValueError('Symlink in isolated audio tree: ' + str(path))
        if path.is_file():
            result[path.relative_to(root).as_posix()] = digest(path)
    return result


def adapt_scope(source):
    records = []
    for relative, before, after in SCOPE_EDITS:
        path = Path(source) / relative
        text = path.read_text()
        if text.count(before) != 1:
            raise ValueError('Pinned audio scope edit anchor changed: ' + relative)
        original = digest(path)
        path.write_text(text.replace(before, after))
        records.append({'path': relative, 'before_sha256': original,
                        'after_sha256': digest(path), 'scope': 'exclude-OPlus-device-extensions'})
    return records



def load_port_series(directory=PORT_SPEC):
    """Validate selected patch bytes and the pinned source/target identities."""
    directory = Path(directory).resolve()
    manifest = directory / 'active-series.json'
    if manifest.is_symlink():
        raise ValueError('Audio port manifest is a symlink')
    record = json.loads(manifest.read_text())
    if (record.get('schema') != 1 or record.get('source_commit') != OPLUS
            or record.get('source_subtree') != AUDIO or record.get('ack_commit') != ACK
            or record.get('after_scope_edits') != 4):
        raise ValueError('Audio port source/target selection mismatch')
    patches, files = record.get('patches'), record.get('files')
    if not isinstance(patches, list) or not patches or not isinstance(files, dict) or not files:
        raise ValueError('Audio port requires selected patches and file readbacks')
    seen = set()
    for item in patches:
        name = item.get('path', '')
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*\.patch', name) or name in seen
                or not re.fullmatch(r'[a-f0-9]{64}', item.get('sha256', ''))):
            raise ValueError('Invalid/duplicate audio port patch path or hash')
        path = directory / name
        if path.is_symlink() or digest(path) != item['sha256']:
            raise ValueError('Audio port patch checksum mismatch: ' + name)
        seen.add(name)
    for name, item in files.items():
        if (not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_./+-]+', name)
                or Path(name).is_absolute() or Path(name).as_posix() != name
                or any(part in ('.', '..', '.git') for part in name.split('/'))
                or not re.fullmatch(r'[a-f0-9]{64}', item.get('after_sha256', ''))
                or (item.get('before_sha256') is not None
                    and not re.fullmatch(r'[a-f0-9]{64}', item['before_sha256']))):
            raise ValueError('Invalid audio port source path or hash')
    return record, digest(manifest)


def apply_port(source, directory=PORT_SPEC):
    """Apply reviewed patches in an isolated Git context and verify every byte."""
    source = Path(source).resolve()
    directory = Path(directory).resolve()
    record, identity = load_port_series(directory)
    before = inventory(source)
    expected = dict(before)
    for name, item in record['files'].items():
        if before.get(name) != item['before_sha256']:
            raise ValueError('Audio port input checksum mismatch: ' + name)
        expected[name] = item['after_sha256']
    # Git can otherwise discover the containing repository and silently skip
    # an ignored M= subtree. Explicit metadata/worktree plus full readback are
    # required; no .git files are placed in or inventoried as audio source.
    with tempfile.TemporaryDirectory(prefix='.audio-patch-git-', dir=source.parent) as temporary:
        metadata = Path(temporary) / '.git'
        subprocess.run(['git', 'init', '-q', '--template=', temporary],
                       check=True, capture_output=True, timeout=30)
        command = ['git', '--git-dir=' + str(metadata), '--work-tree=' + str(source), 'apply']
        for item in record['patches']:
            patch = str(directory / item['path'])
            for flags in (['--check'], []):
                outcome = subprocess.run(command + flags + ['--whitespace=error-all', patch],
                                         cwd=source, check=True, capture_output=True,
                                         text=True, timeout=30)
                if outcome.stdout or outcome.stderr:
                    raise ValueError('Unexpected audio patch application diagnostic: ' + item['path'])
    after = inventory(source)
    if after != expected:
        differences = sorted(name for name in after.keys() | expected.keys()
                             if after.get(name) != expected.get(name))
        raise ValueError('Audio port final source mismatch: ' + ', '.join(differences[:12]))
    return {'manifest_sha256': identity, 'patches': record['patches'],
            'verified_files': record['files'], 'complete_source_inventory_verified': True,
            'kernel_compile_verified': False, 'hardware_runtime_verified': False}


def config_header(kernel, vendor):
    """Emit evaluated vendor config only, never code or success fallbacks."""
    lines = ['/* Actual evaluated vendor options for external Khaje audio. */']
    omitted = []
    for name, value in sorted(vendor.items()):
        if (value == 'n' or kernel.get(name) == value):
            continue
        if ((name.startswith('CONFIG_ARCH_') and name != 'CONFIG_ARCH_KHAJE')
                or 'OPLUS' in name or 'HYBRIDSWAP' in name):
            omitted.append(name)
            continue
        macro, literal = (name + '_MODULE', '1') if value == 'm' else (name, '1' if value == 'y' else value)
        lines.extend((f'#ifndef {macro}', f'#define {macro} {literal}', '#endif'))
    return '\n'.join(lines) + '\n', omitted


def verify_kernel_autoconf(kernel, text):
    expected = {}
    for name, value in kernel.items():
        if value != 'n':
            macro, literal = (name + '_MODULE', '1') if value == 'm' else (name, '1' if value == 'y' else value)
            expected[macro] = literal
    actual = {}
    for name, value in re.findall(r'^#define (CONFIG_[A-Za-z0-9_]+) (.+)$', text, re.M):
        if name in actual:
            raise ValueError('Duplicate kernel autoconf macro: ' + name)
        actual[name] = value
    if actual != expected:
        different = sorted(name for name in actual.keys() | expected.keys()
                           if actual.get(name) != expected.get(name))
        raise ValueError('Compiled kernel autoconf/config mismatch: ' + ', '.join(different[:12]))


def token_audit(source):
    result = {token: {'risk': risk, 'locations': []} for token, risk in UNRESOLVED.items()}
    for path in sorted(Path(source).rglob('*')):
        if path.suffix not in ('.c', '.h'):
            continue
        for number, line in enumerate(path.read_text(errors='surrogateescape').splitlines(), 1):
            for token in UNRESOLVED:
                if token in line:
                    result[token]['locations'].append({'path': path.relative_to(source).as_posix(), 'line': number})
    return {'scope': 'source token observations; compiler reachability not asserted',
            'generic_wrapper_used': False, 'unresolved_api_observations': result}


def build_support_module(name):
    """Load the selected local helper, including the generated overlay layout."""
    if name not in ('pdr_build', 'module_abi'):
        raise ValueError('Unsupported audio build helper')
    path = (Path(__file__).with_name('hmos_' + name + '.py')
            if Path(__file__).name == 'hmos_audio_build.py'
            else ROOT / 'tools' / (name + '.py'))
    if not path.is_file() or path.is_symlink():
        raise ValueError('Missing selected audio build helper: ' + str(path))
    spec = importlib.util.spec_from_file_location('audio_' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_pdr_inputs(build_root, kernel_config, vendor_config, release):
    """Require real source receipts and built exports, not source/build causality.

    GKI and SoC are alternative provider implementations, not a simultaneous
    load set. This finite check does not establish their consumer CRC closure.
    """
    pdr, abi = build_support_module('pdr_build'), build_support_module('module_abi')
    manifest, identity = pdr.load_manifest()
    k618 = Path(build_root) / 'k618'
    paths = {'pdr_preparation_tool': Path(pdr.__file__),
             'pdr_export_audit_tool': Path(abi.__file__),
             'pdr_manifest': pdr.SPEC / pdr.MANIFEST}
    for provider, item in manifest['providers'].items():
        paths['pdr_' + provider + '_patch'] = pdr.SPEC / item['patch']['path']
    variants = (
        ('ack', k618 / 'ws/common', k618 / 'out-gki',
         'drivers/soc/qcom/pdr_interface', kernel_config),
        ('soc', k618 / 'soc', k618 / 'soc', 'pdr_interface', vendor_config),
    )
    symbols = ('pdr_add_service_lookup', 'pdr_add_lookup', 'pdr_handle_alloc',
               'pdr_handle_release', 'pdr_restart_pd')
    records = {}
    for provider, source, output, owner, selected in variants:
        if any(selected.get('CONFIG_' + name) != 'm'
               for name in ('QCOM_PDR_HELPERS', 'QCOM_PDR_MSG')):
            raise ValueError('Audio requires both configured PDR modules: ' + provider)
        source_record = pdr.verify_source(provider, source)
        for name in (*pdr.FILES, pdr.DEFAULT_RECEIPT):
            paths['pdr_' + provider + '_' + name.replace('/', '_')] = source / name
        symvers = output / 'Module.symvers'
        module_path = output / (owner + '.ko')
        rows = abi.symvers(abi.read_regular(symvers, abi.MAX_TABLE))
        module = abi.ElfModule(abi.read_regular(module_path))
        if module.name != 'pdr_interface' or module.vermagic.split()[0:1] != [release]:
            raise ValueError('PDR module identity/release mismatch: ' + provider)
        exports = {}
        for name in symbols:
            matching = {key: value for key, value in rows.items() if key[1] == name}
            row = matching.get((owner, name))
            actual = module.exports.get(name)
            if (len(matching) != 1 or row is None or actual is None
                    or row['export'] != 'EXPORT_SYMBOL_GPL' or row['namespace']
                    or actual != {**row, 'protected': False}):
                raise ValueError('PDR built export/CRC metadata mismatch: ' + provider + ':' + name)
            exports[name] = row
        paths['pdr_' + provider + '_module'] = module_path
        paths['pdr_' + provider + '_symvers'] = symvers
        records[provider] = {
            'source_receipt_sha256': digest(source / pdr.DEFAULT_RECEIPT),
            'source_identity': source_record['source_identity'],
            'module_sha256': digest(module_path), 'module_owner': owner,
            'module_vermagic': module.vermagic, 'exports': exports,
        }
    return paths, {'manifest_sha256': identity, 'providers': records,
                   'scope': 'two-file source consistency and five built exports per alternative provider',
                   'source_to_compiled_module_causality_verified': False,
                   'selected_consumer_crc_closure_verified': False,
                   'module_load_verified': False, 'physical_runtime_verified': False}


def validate_inputs(build_root, integration):
    build_root, integration = Path(build_root), Path(integration)
    if git(integration, 'rev-parse', 'HEAD').decode().strip() != INTEGRATION_COMMIT:
        raise ValueError('Audio requires the pinned upstream integration')
    spec_path = integration / 'provenance/input-sources-gate1.json'
    # Read the specification from the pinned Git blob as well as checking the
    # worktree bytes. Previously edited source checkouts are never substituted.
    pinned = git(integration, 'show', INTEGRATION_COMMIT + ':provenance/input-sources-gate1.json')
    if spec_path.read_bytes() != pinned:
        raise ValueError('Pinned bootstrap source specification was modified')
    spec = json.loads(pinned)
    by_path = {item['path']: item for item in spec['repositories']}
    pins = {'k618/ws/common': ACK, 'k618/src/oplus-modules': OPLUS,
            'k618/ws/prebuilts/clang/host/linux-x86': CLANG_REVISION}
    for path, expected in pins.items():
        if by_path[path]['revision'] != expected:
            raise ValueError('Bootstrap/audio source pin disagreement: ' + path)
        if git(build_root / path, 'rev-parse', 'HEAD').decode().strip() != expected:
            raise ValueError('Prepared source revision mismatch: ' + path)
    soc = build_root / 'k618/soc'
    tree = git(soc, 'rev-parse', 'HEAD^{tree}').decode().strip()
    if tree != by_path['k618/soc']['target_tree']:
        raise ValueError('Prepared SoC base tree differs from the pinned reconstruction')
    k618 = build_root / 'k618'
    paths = {'kernel_config': k618 / 'out-gki/.config',
             'kernel_autoconf': k618 / 'out-gki/include/generated/autoconf.h',
             'kernel_release': k618 / 'out-gki/include/config/kernel.release',
             'kernel_symvers': k618 / 'out-gki/Module.symvers',
             'kernel_system_map': k618 / 'out-gki/System.map',
             'vendor_config': k618 / 'soc-kconfig/.config',
             'vendor_autoconf': soc / 'gen/autoconf_vendor.h',
             'soc_symvers': soc / 'Module.symvers',
             'soc_kbuild': soc / 'Kbuild', 'soc_modules': soc / 'gen/modules.json'}
    for name, path in paths.items():
        if not path.is_file() or path.is_symlink() or not path.stat().st_size:
            raise ValueError('Missing compiled/current audio prerequisite ' + name + ': ' + str(path))
    actual = config(paths['kernel_config'].read_text())
    verify_kernel_autoconf(actual, paths['kernel_autoconf'].read_text())
    for option in ('MODULES', 'MODVERSIONS', 'SND', 'SND_SOC', 'SND_PCM', 'OF', 'GPIOLIB', 'REGMAP', 'DMA_SHARED_BUFFER', 'RPMSG'):
        if actual.get('CONFIG_' + option) not in ('y', 'm'):
            raise ValueError('Audio requires actual enabled kernel CONFIG_' + option)
    if any(actual.get('CONFIG_' + option) != 'y' for option in ('MODULES', 'MODVERSIONS')):
        raise ValueError('Audio requires actual CONFIG_MODULES=y and CONFIG_MODVERSIONS=y')
    release = paths['kernel_release'].read_text().strip()
    if not release.startswith('6.18.') or any(c.isspace() for c in release):
        raise ValueError('Audio requires the compiled 6.18 kernel release')
    vendor = config(paths['vendor_config'].read_text())
    # Require the actual vendor-generated config header, not a free-form header
    # that could inject functions. Recreate its canonical pinned generator form.
    original = ["/* generated by kernel-6.18/k618_soc_kbuild.py: the evaluated vendor options the kernel's",
                ' * own autoconf.h does not have */']
    for name, value in sorted(vendor.items()):
        if value == 'n' or actual.get(name) == value:
            continue
        macro, literal = (name + '_MODULE', '1') if value == 'm' else (name, '1' if value == 'y' else value)
        original += [f'#ifndef {macro}', f'#define {macro} {literal}', '#endif']
    if paths['vendor_autoconf'].read_text() != '\n'.join(original) + '\n':
        raise ValueError('Current vendor header does not match evaluated GKI/SoC configuration')
    provider_paths, provider_record = validate_pdr_inputs(build_root, actual, vendor, release)
    paths.update(provider_paths)
    for name in (CLANG + '/clang', CLANG + '/ld.lld'):
        if not os.access(k618 / 'ws' / name, os.X_OK):
            raise ValueError('Missing executable pinned audio toolchain: ' + name)
    return paths, {'source_pins': pins, 'soc_base_tree': tree, 'kernel_release': release,
                   'provider_prerequisites': provider_record,
                   'input_files': {name: {'path': str(path), 'sha256': digest(path)} for name, path in paths.items()},
                   'kernel_config': actual, 'vendor_config': vendor}


def build_shell(build_root, source, header, jobs):
    if not 1 <= jobs <= 4:
        raise ValueError('Audio jobs must be between one and four')
    build_root, source, header = map(lambda p: Path(p).resolve(), (build_root, source, header))
    if any(re.search(r'\s', str(path)) for path in (build_root, source, header)):
        raise ValueError('Kbuild audio paths cannot contain whitespace')
    k618 = build_root / 'k618'
    kernel, output, soc = k618 / 'ws/common', k618 / 'out-gki', k618 / 'soc'
    args = ['make', '-C', str(kernel), 'O=' + str(output), 'ARCH=arm64', 'LLVM=1', 'LLVM_IAS=1',
            'M=' + str(source), 'modules', '-j' + str(jobs), 'KERNEL_SRC=' + str(kernel),
            'KERNEL_ROOT=' + str(kernel), 'AUDIO_ROOT=' + str(source), 'MODNAME=audio_dlkm',
            'CONFIG_ARCH_KHAJE=y', 'KBUILD_EXTRA_SYMBOLS=' + str(soc / 'Module.symvers'),
            'NOSTDINC_FLAGS=-nostdinc -I' + str(soc / 'include') + ' -I' + str(soc / 'include/uapi'),
            'KCFLAGS=-include ' + str(header) + ' -DCONFIG_ARCH_KHAJE=1',
            # Make uses nonempty truth, so '=0' would incorrectly enable -w.
            'KBUILD_MODPOST_WARN=', 'KBUILD_MODPOST_NOFINAL=']
    return '#!/usr/bin/env bash\nset -euo pipefail\nexec ' + shlex.join(args) + '\n'


def build_env(build_root):
    keep = ('HOME', 'USER', 'LOGNAME', 'SHELL', 'TMPDIR', 'LANG', 'LC_ALL',
            'SOURCE_DATE_EPOCH', 'KBUILD_BUILD_TIMESTAMP', 'LIBCLANG_PATH')
    env = {name: os.environ[name] for name in keep if name in os.environ}
    workspace = Path(build_root) / 'k618/ws'
    bins = [workspace / CLANG, workspace / 'prebuilts/rust-toolchain/linux-x86/1.91.1.p3/bin',
            workspace / 'prebuilts/clang-tools/linux-x86/bin',
            workspace / 'prebuilts/kernel-build-tools/linux_musl-x86/bin',
            workspace / 'prebuilts/build-tools/linux-x86/bin']
    env.update(PATH=os.pathsep.join(map(str, bins)) + ':/usr/bin:/bin',
               KBUILD_GENDWARFKSYMS_STABLE='1', KBUILD_BUILD_HOST='build-host',
               KBUILD_BUILD_USER='build-user', KBUILD_BUILD_VERSION='1')
    return env


def invoke_build(script, log, env):
    with Path(log).open('wb') as stream:
        return subprocess.run(['bash', str(script)], stdout=stream, stderr=subprocess.STDOUT,
                              env=env, check=False).returncode


def elf_modinfo(path):
    """Parse a real ELF64 LE AArch64 relocatable, never execute a module."""
    data = Path(path).read_bytes()
    if (len(data) < 64 or data[:7] != b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<HH', data, 16) != (1, 183)):
        raise ValueError('Audio output is not ELF64 AArch64 ET_REL: ' + str(path))
    offset = struct.unpack_from('<Q', data, 40)[0]
    size, count, names_index = struct.unpack_from('<HHH', data, 58)
    if size != 64 or not count or names_index >= count or offset + size * count > len(data):
        raise ValueError('Invalid audio ELF section table')
    sections = [struct.unpack_from('<IIQQQQIIQQ', data, offset + size * i) for i in range(count)]
    for section in sections:
        if section[1] != 8 and section[4] + section[5] > len(data):
            raise ValueError('Invalid audio ELF section bounds')
    names = sections[names_index]
    strings = data[names[4]:names[4] + names[5]]
    found = []
    for section in sections:
        if section[0] >= len(strings):
            raise ValueError('Invalid audio ELF section name')
        if strings[section[0]:].split(b'\0', 1)[0] == b'.modinfo':
            found.append(data[section[4]:section[4] + section[5]])
    if len(found) != 1:
        raise ValueError('Expected one audio .modinfo section')
    info = {}
    for item in found[0].split(b'\0'):
        if b'=' in item:
            name, value = item.decode('utf-8').split('=', 1)
            info.setdefault(name, []).append(value)
    return info


def normalize(name):
    return name.removesuffix('.ko').replace('-', '_')


def verify_outputs(source, build_root, release, build_exit, log):
    # A nonzero global Kbuild/modpost result disqualifies even valid partial .ko.
    if build_exit != 0:
        raise ValueError('Audio Kbuild/modpost failed with exit ' + str(build_exit))
    text = Path(log).read_text(errors='replace')
    if ('MODPOST ' not in text or re.search(r'(?:ERROR|WARNING): modpost:', text)):
        raise ValueError('Audio requires visible successful global modpost without modpost diagnostics')
    source = Path(source)
    symvers, order = source / 'Module.symvers', source / 'modules.order'
    if not symvers.is_file() or not symvers.stat().st_size or not order.is_file():
        raise ValueError('Audio global modpost output/order is absent')
    outputs = {}
    for path in sorted(source.rglob('*.ko')):
        if path.is_symlink() or path.name in outputs:
            raise ValueError('Duplicate/symlink audio module output: ' + path.name)
        info = elf_modinfo(path)
        if (info.get('name') != [normalize(path.name)] or len(info.get('vermagic', [])) != 1
                or not info['vermagic'][0].split()
                or info['vermagic'][0].split()[0] != release or len(info.get('depends', [])) != 1):
            raise ValueError('Audio module identity/vermagic/dependencies mismatch: ' + path.name)
        outputs[path.name] = {'path': str(path), 'sha256': digest(path), 'bytes': path.stat().st_size,
                              'modinfo': info}
    missing = sorted(REQUIRED.keys() - outputs.keys())
    if missing:
        raise ValueError('Missing exact audio outputs: ' + ', '.join(missing))
    if len({normalize(name) for name in outputs}) != len(outputs):
        raise ValueError('Audio outputs have ambiguous normalized module identities')
    ordered = [Path(line.strip()).name for line in order.read_text().splitlines() if line.strip()]
    if len(ordered) != len(set(ordered)) or set(ordered) != outputs.keys():
        raise ValueError('Audio modules.order does not match actual fresh outputs')
    # Resolve dependency metadata to real compiled files with the same release.
    available = {normalize(name) for name in outputs}
    needed = {name for item in outputs.values() for name in item['modinfo']['depends'][0].split(',') if name}
    providers = {}
    k618 = Path(build_root) / 'k618'
    candidate_paths = {}
    for root in (k618 / 'out-gki', k618 / 'soc'):
        for path in root.rglob('*.ko'):
            name = normalize(path.name)
            candidate_paths.setdefault(name, []).append(path)
    checked = set(available)
    while needed - checked:
        name = sorted(needed - checked)[0]
        candidates = candidate_paths.get(name, [])
        if not candidates:
            raise ValueError('Audio dependency module absent: ' + name)
        # Multiple locations must contain exactly the same module bytes. No
        # basename alone is accepted as a unique dependency identity.
        if len({digest(path) for path in candidates}) != 1:
            raise ValueError('Ambiguous compiled audio dependency: ' + name)
        for path in candidates:
            if path.is_symlink():
                raise ValueError('Symlink audio dependency: ' + str(path))
            info = elf_modinfo(path)
            if (info.get('name') != [name] or len(info.get('vermagic', [])) != 1
                    or not info['vermagic'][0].split()
                    or info['vermagic'][0].split()[0] != release or len(info.get('depends', [])) != 1):
                raise ValueError('Audio dependency has wrong identity/release: ' + str(path))
            available.add(name)
            providers.setdefault(name, []).append({'path': str(path), 'sha256': digest(path)})
            needed.update(dep for dep in info['depends'][0].split(',') if dep)
        checked.add(name)
    return outputs, providers


def publication_names(modules):
    """Required names plus their in-family dependency closure, not all configs."""
    if REQUIRED.keys() - modules.keys():
        raise ValueError('Cannot publish an incomplete audio family')
    by_name = {normalize(name): name for name in modules}
    if len(by_name) != len(modules):
        raise ValueError('Ambiguous audio publication module identities')
    selected, pending = set(), list(REQUIRED)
    while pending:
        name = pending.pop()
        if name in selected:
            continue
        selected.add(name)
        info = modules[name]['modinfo']
        if len(info.get('depends', [])) != 1:
            raise ValueError('Missing verified audio dependency metadata: ' + name)
        for dependency in info['depends'][0].split(','):
            if dependency in by_name:
                pending.append(by_name[dependency])
    return selected


def clear_published(build_root):
    """Invalidate only this scope's old outputs before any new attempt."""
    target = Path(build_root) / 'k618/tpmods'
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError('Refusing a non-directory/symlink audio publication root')
    names = set(REQUIRED)
    previous = Path(build_root) / 'tapas-audio-report.json'
    if previous.is_file():
        record = json.loads(previous.read_text())
        support = record.get('published_support_modules', {})
        if support:
            pins = {'k618/ws/common': ACK, 'k618/src/oplus-modules': OPLUS,
                    'k618/ws/prebuilts/clang/host/linux-x86': CLANG_REVISION}
            if (record.get('schema') != 1 or record.get('gate') != GATE
                    or record.get('all_required_modules_compiled') is not True
                    or record.get('required') != sorted(REQUIRED)
                    or record.get('tool_sha256') != digest(__file__)
                    or record.get('source_receipt', {}).get('commit') != OPLUS
                    or record.get('inputs', {}).get('source_pins') != pins
                    or not isinstance(support, dict)
                    or not isinstance(record.get('published_modules'), dict)
                    or set(record['published_modules']) != set(REQUIRED) | support.keys()):
                raise ValueError('Cannot validate previous audio support publication receipt')
            if publication_names(record['modules']) != set(record['published_modules']):
                raise ValueError('Previous audio support publication differs from dependency closure')
            for name, item in support.items():
                if (not re.fullmatch(r'[A-Za-z0-9_-]+\.ko', name) or name in REQUIRED
                        or not isinstance(item, dict) or set(item) != {'path', 'sha256', 'bytes'}
                        or item != record['published_modules'].get(name)
                        or item.get('path') != str(target / name)
                        or not re.fullmatch(r'[0-9a-f]{64}', item.get('sha256', ''))
                        or type(item.get('bytes')) is not int or item['bytes'] <= 0):
                    raise ValueError('Unexpected previous audio support publication: ' + str(name))
                path = target / name
                if path.is_symlink() or (path.exists() and (not path.is_file()
                        or path.stat().st_size != item['bytes'] or digest(path) != item['sha256'])):
                    raise ValueError('Previous audio support bytes changed: ' + name)
                names.add(name)
    paths = [target / name for name in sorted(names)]
    for path in paths:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError('Refusing a symlink/non-file audio publication target: ' + str(path))
    removed = []
    for path in paths:
        if path.exists():
            path.unlink()
            removed.append(str(path))
    return removed


def publish_verified(build_root, modules):
    """Publish the verified family closure, cleaning on partial-copy error."""
    names = publication_names(modules)
    target = Path(build_root) / 'k618/tpmods'
    # Never overwrite a concurrently produced or unrecognized replacement.
    if target.is_symlink():
        raise ValueError('Refusing a symlink audio publication root')
    target.mkdir(parents=True, exist_ok=True)
    if any((target / name).exists() or (target / name).is_symlink() for name in names):
        raise ValueError('Audio publication targets were recreated during the build')
    published = {}
    with tempfile.TemporaryDirectory(prefix='.audio-publish-', dir=target) as temporary:
        staging = Path(temporary)
        for name in sorted(names):
            item = modules[name]
            shutil.copy2(item['path'], staging / name)
            if digest(staging / name) != item['sha256']:
                raise ValueError('Verified audio publication copy mismatch: ' + name)
        try:
            for name in sorted(names):
                path = target / name
                if path.exists() or path.is_symlink():
                    raise ValueError('Audio publication target changed: ' + str(path))
                (staging / name).replace(path)
                published[name] = {'path': str(path), 'sha256': digest(path),
                                   'bytes': path.stat().st_size}
        except (OSError, ValueError):
            # Only paths created by this publication, with the same verified
            # bytes, are eligible for cleanup. Never follow symlinks.
            for name, item in published.items():
                path = target / name
                if path.is_file() and not path.is_symlink() and digest(path) == item['sha256']:
                    path.unlink()
            raise
    return published


def run(build_root, integration=INTEGRATION, jobs=4):
    build_root = Path(build_root).resolve()
    build_root.mkdir(parents=True, exist_ok=True)
    attempts = build_root / 'k618/audio-attempts'
    attempts.mkdir(parents=True, exist_ok=True)
    attempt = Path(tempfile.mkdtemp(prefix='attempt-', dir=attempts))
    log = attempt / 'build.log'
    log.write_text('Audio input preparation started; compiler not invoked yet.\n')
    result = {'schema': 1, 'gate': GATE, 'tool_sha256': digest(__file__),
              'status': 'preparation-failed', 'attempt': str(attempt), 'required': sorted(REQUIRED),
              'required_count': len(REQUIRED), 'all_required_modules_compiled': False,
              'harmonyos7_runtime_verified': False, 'hdi_verified': False,
              'flashable': False, 'build_exit_code': None, 'build_log': str(log)}
    rc = 2
    try:
        previous = build_root / 'tapas-audio-report.json'
        if previous.is_file():
            shutil.copy2(previous, attempt / 'previous-result.json')
        result['cleared_previous_outputs'] = clear_published(build_root)
        paths, inputs = validate_inputs(build_root, integration)
        result['inputs'] = {key: value for key, value in inputs.items() if not key.endswith('_config')}
        source = attempt / 'audio-kernel'
        record = export_source(build_root / 'k618/src/oplus-modules', source)
        write_json(attempt / 'source-inventory.json', record)
        result['source_receipt'] = {'path': str(attempt / 'source-inventory.json'),
                                    'sha256': digest(attempt / 'source-inventory.json'),
                                    'git_tree': record['git_tree'], 'commit': record['commit'],
                                    'archive_sha256': record['archive_sha256']}
        selected = verify_selection(source)
        result['selected_audio_config'] = selected
        result['scope_edits'] = adapt_scope(source)
        result['source_port'] = apply_port(source)
        header = attempt / 'vendor-config.h'
        text, omitted = config_header(inputs['kernel_config'], inputs['vendor_config'])
        header.write_text(text)
        result['omitted_vendor_options'] = omitted
        result['compatibility_audit'] = token_audit(source)
        before = inventory(source)
        write_json(attempt / 'adapted-source-inventory.json', before)
        result['adapted_source_inventory_sha256'] = digest(attempt / 'adapted-source-inventory.json')
        script = attempt / 'build.sh'
        script.write_text(build_shell(build_root, source, header, jobs))
        result['build_script_sha256'] = digest(script)
        result['config_header_sha256'] = digest(header)
        result['status'] = 'compile-failed'
        build_exit = invoke_build(script, log, build_env(build_root))
        result['build_exit_code'] = build_exit
        for name, path in paths.items():
            if digest(path) != inputs['input_files'][name]['sha256']:
                raise ValueError('Prepared audio prerequisite changed during build: ' + name)
        for relative, expected in before.items():
            if digest(source / relative) != expected:
                raise ValueError('Audio source changed during build: ' + relative)
        if digest(header) != result['config_header_sha256'] or digest(script) != result['build_script_sha256']:
            raise ValueError('Audio build control input changed during build')
        outputs, providers = verify_outputs(source, build_root, inputs['kernel_release'], build_exit, log)
        # Copy only after the entire scope and its dependency metadata pass.
        payload = attempt / 'modules'
        payload.mkdir()
        for name, item in outputs.items():
            shutil.copy2(item['path'], payload / name)
            if digest(payload / name) != item['sha256']:
                raise ValueError('Audio payload copy mismatch: ' + name)
        published = publish_verified(build_root, outputs)
        result.update(status='all-audio-modules-built-runtime-unverified',
                      all_required_modules_compiled=True, modules=outputs,
                      dependency_providers=providers, payload=str(payload),
                      audio_symvers_sha256=digest(source / 'Module.symvers'),
                      published_modules=published,
                      published_support_modules={name: item for name, item in published.items() if name not in REQUIRED})
        rc = 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, tarfile.TarError, struct.error) as error:
        result['error'] = str(error)
        # Keep partial output evidence, never copy it into a coverage payload.
        result['partial_module_paths'] = [str(path) for path in sorted(attempt.rglob('*.ko'))]
    finally:
        result['build_log_sha256'] = digest(log)
        write_json(attempt / 'result.json', result)
        write_json(build_root / 'tapas-audio-report.json', result)
    print(json.dumps({key: result[key] for key in ('status', 'all_required_modules_compiled', 'build_log')}, sort_keys=True))
    if result.get('error'):
        print('ERROR: ' + result['error'], file=sys.stderr)
        print(log.read_text(errors='replace')[-16000:], file=sys.stderr)
    return rc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['run'])
    parser.add_argument('--build-root', required=True)
    parser.add_argument('--integration', default=str(INTEGRATION))
    parser.add_argument('--jobs', type=int, choices=range(1, 5), default=4)
    args = parser.parse_args()
    if os.environ.get('K618_LIMITS_VERIFIED') != '1':
        parser.error('Run audio through the verified resource-limited build action')
    return run(args.build_root, args.integration, args.jobs)


if __name__ == '__main__':
    sys.exit(main())
