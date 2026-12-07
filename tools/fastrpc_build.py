#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify carried FastRPC and run a strict, quarantined compiler diagnostic.

The pinned candidate has unresolved memory-ownership defects. Even a successful
make is diagnostic evidence only: this tool never publishes or credits a module.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / 'patches/fastrpc/source.json'
INTEGRATION = ROOT / 'kernel/sm6225'
MODULE = 'frpc-adsprpc.ko'
PIN = '1f827a7e2a48521534a1e8eccf115a56d91b0246'
ACK = 'ff4a6c3bb0f471a9dd186293a47b62c83829b97d'
CLANG_REV = '4a7d0a5e443c27d8f68fbd46abfab464e1355a69'
CLANG = 'prebuilts/clang/host/linux-x86/clang-r584948c/bin'
DEPENDENCY_CONFIG = ('QCOM_MEM_BUF_DEV', 'QCOM_SECURE_BUFFER',
                     'QCOM_LAZY_MAPPING', 'QCOM_MINIDUMP', 'QCOM_IPC_LOGGING')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def git(path, *args):
    return subprocess.check_output(['git', '-C', str(path), *args])


def manifest(path=SPEC):
    spec = json.loads(Path(path).read_text())
    if (spec.get('schema') != 1 or spec.get('module') != MODULE
            or spec.get('integration_commit') != PIN or spec.get('ack_commit') != ACK
            or spec.get('source_subtree') != 'patches/adsprpc-515'
            or spec.get('status') != 'blocked-source-diagnostic-only'
            or not spec.get('safety_blockers')
            or spec.get('objects') != ['adsprpc.o', 'adsprpc_rpmsg.o', 'adsprpc_compat.o']):
        raise ValueError('Unexpected FastRPC diagnostic manifest/pins')
    names = [item['path'] for item in spec['files']]
    if (len(names) != len(set(names)) or any(not safe_path(p) for p in names)
            or set(spec['objects']) - {p[:-2] + '.o' for p in names if p.endswith('.c')}):
        raise ValueError('Invalid FastRPC source paths/object selection')
    return spec


def safe_path(name):
    path = Path(name)
    return bool(name) and not path.is_absolute() and '..' not in path.parts and '\\' not in name


def regular(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError('Missing regular nonempty input: ' + str(path))
    return path


def source_check(integration=INTEGRATION, references=None, target_dtb=None):
    spec = manifest()
    integration = Path(integration).resolve()
    if git(integration, 'rev-parse', 'HEAD').decode().strip() != PIN:
        raise ValueError('FastRPC requires the pristine pinned integration commit')
    if git(integration, 'status', '--porcelain', '--untracked-files=no').strip():
        raise ValueError('Tracked integration source is modified')
    subtree = spec['source_subtree']
    listed = git(integration, 'ls-tree', '-r', '--name-only', PIN, '--', subtree).decode().splitlines()
    if set(listed) != {subtree + '/' + item['path'] for item in spec['files']}:
        raise ValueError('FastRPC manifest does not cover the complete carried subtree')
    files = {}
    for item in spec['files']:
        path = regular(integration / subtree / item['path'])
        data = git(integration, 'show', PIN + ':' + subtree + '/' + item['path'])
        if (len(data) != item['bytes'] or hashlib.sha256(data).hexdigest() != item['sha256']
                or digest(path) != item['sha256']):
            raise ValueError('Pinned FastRPC checksum mismatch: ' + item['path'])
        files[item['path']] = {'bytes': len(data), 'sha256': item['sha256']}
    checked = []
    if references is not None:
        for item in spec['references']:
            path = regular(Path(references) / (item['repository'] + '-reference') / item['path'])
            if path.stat().st_size != item['bytes'] or digest(path) != item['sha256']:
                raise ValueError('Pinned FastRPC API reference drift: ' + str(path))
            checked.append(item['repository'] + ':' + item['path'])
    target_verified = False
    if target_dtb is not None:
        if digest(regular(target_dtb)) != spec['target_reference']['artifact_sha256']:
            raise ValueError('Unexpected FastRPC target-reference DTB')
        # Use the pinned integration reader, whose complete source is addressed
        # by PIN, only after the pristine checkout check above.
        loader = importlib.util.spec_from_file_location('_fastrpc_fdt', integration / 'tools/fdt.py')
        fdt = importlib.util.module_from_spec(loader)
        sys.modules[loader.name] = fdt
        loader.loader.exec_module(fdt)
        nodes = dict(fdt.Fdt.parse(Path(target_dtb).read_bytes()).root.walk())
        for node in spec['target_reference']['nodes']:
            actual = nodes.get(node['path'])
            if actual is None or actual.string('status') != node['local_status']:
                raise ValueError('FastRPC target node/status mismatch: ' + node['path'])
            compatible = [s.decode() for s in actual.props['compatible'].split(b'\0') if s]
            if compatible != node['compatible']:
                raise ValueError('FastRPC target compatible mismatch: ' + node['path'])
        target_verified = True
    return {'schema': 1, 'status': spec['status'], 'module': MODULE,
            'integration_commit': PIN, 'source_manifest_sha256': digest(SPEC),
            'tool_sha256': digest(__file__), 'source_files': files,
            'references_checked': checked, 'target_reference': spec['target_reference'],
            'target_reference_revalidated': target_verified,
            'safety_blockers': spec['safety_blockers'], 'module_compiled': False,
            'coverage_eligible': False, 'harmonyos7_runtime_verified': False}


def kbuild():
    # Replace only the old build descriptor, not driver C/H. In particular do
    # not inherit the carried -Wno-format/-Wno-missing-prototypes flags.
    return ('# Generated FastRPC diagnostic only; no deployment approval.\n'
            'obj-m += frpc-adsprpc.o\n'
            'frpc-adsprpc-y := adsprpc.o adsprpc_rpmsg.o adsprpc_compat.o\n'
            'ccflags-y += -I$(src) -I$(src)/include -I$(src)/include/uapi\n'
            'ccflags-y += -Werror -Wmissing-prototypes -Wmissing-declarations\n'
            'ccflags-y += -DCONFIG_MSM_ADSPRPC_MODULE=1\n')


def materialize(destination, integration=INTEGRATION):
    record = source_check(integration)
    spec = manifest()
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    for name in record['source_files']:
        path = destination / ('Kbuild.carried' if name == 'Kbuild' else name)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(integration) / spec['source_subtree'] / name, path)
    (destination / 'Kbuild').write_text(kbuild())
    record['generated_files'] = {str(p.relative_to(destination)): digest(p)
                                 for p in sorted(destination.rglob('*')) if p.is_file()}
    write_json(destination / 'source-receipt.json', record)
    return record


def config(path):
    values = {}
    for line in regular(path).read_text().splitlines():
        match = re.fullmatch(r'(CONFIG_\w+)=(y|m|n|[-+0-9a-fx]+|"[^"\n]*")', line)
        unset = re.fullmatch(r'# (CONFIG_\w+) is not set', line)
        if match:
            if match[1] in values:
                raise ValueError('Duplicate configuration option: ' + match[1])
            values[match[1]] = match[2]
        elif unset:
            if unset[1] in values:
                raise ValueError('Duplicate configuration option: ' + unset[1])
            values[unset[1]] = 'n'
        elif line and not line.startswith('#'):
            raise ValueError('Unexpected configuration line: ' + line)
    return values


def check_options(values, required, label):
    for key, allowed in required.items():
        if values.get('CONFIG_' + key) not in allowed:
            raise ValueError('FastRPC requires actual ' + label + ' CONFIG_' + key + '=' + '/'.join(allowed))


def exports(paths):
    symbols = {}
    for path in paths:
        for line in regular(path).read_text().splitlines():
            row = line.split()
            if len(row) < 4 or not re.fullmatch(r'0x[0-9a-fA-F]{8}', row[0]):
                raise ValueError('Malformed compiled Module.symvers: ' + str(path))
            key = row[1]
            if key in symbols and symbols[key][:2] != row[:1] + row[2:3]:
                raise ValueError('Conflicting dependency symbol CRC/provider: ' + key)
            symbols[key] = row[:1] + row[2:3]
    return symbols


def validate_inputs(build_root):
    root = Path(build_root).resolve() / 'k618'
    kernel, output, soc = root / 'ws/common', root / 'out-gki', root / 'soc'
    spec = manifest()
    for name, path in (('ACK kernel', kernel), ('reconstructed SoC', soc)):
        if not (path / '.git').exists():
            raise ValueError('Missing prepared FastRPC ' + name + ' checkout: ' + str(path))
    if git(kernel, 'rev-parse', 'HEAD').decode().strip() != ACK:
        raise ValueError('FastRPC requires the pinned ACK commit')
    if git(soc, 'rev-parse', 'HEAD^{tree}').decode().strip() != spec['soc_target_tree']:
        raise ValueError('FastRPC requires the pinned reconstructed SoC tree')
    clang_repo = root / 'ws/prebuilts/clang/host/linux-x86'
    if git(clang_repo, 'rev-parse', 'HEAD').decode().strip() != CLANG_REV:
        raise ValueError('FastRPC requires the pinned clang toolchain')
    for name in ('clang', 'ld.lld'):
        if not os.access(root / 'ws' / CLANG / name, os.X_OK):
            raise ValueError('Missing executable pinned FastRPC toolchain: ' + name)
    paths = {'kernel_config': output / '.config', 'kernel_symvers': output / 'Module.symvers',
             'kernel_release': output / 'include/config/kernel.release',
             'kernel_autoconf': output / 'include/generated/autoconf.h',
             'vendor_config': root / 'soc-kconfig/.config', 'soc_symvers': soc / 'Module.symvers'}
    for path in paths.values():
        regular(path)
    # These are the actual unchanged critical headers supplied to this build;
    # never shadow the ACK SCM declaration with an invented local prototype.
    for item in spec['references']:
        if not item['path'].startswith('include/'):
            continue
        base = kernel if item['repository'] == 'ack' else soc
        path = regular(base / item['path'])
        if digest(path) != item['sha256']:
            raise ValueError('FastRPC dependency header drift: ' + str(path))
        paths[item['repository'] + ':' + item['path']] = path
    actual, vendor = config(paths['kernel_config']), config(paths['vendor_config'])
    check_options(actual, spec['required_kernel_config'], 'kernel')
    check_options(vendor, spec['required_vendor_config'], 'evaluated SoC')
    # The generated kernel header must match .config, rather than a hand-made
    # config snapshot paired with unrelated objects.
    macros = dict(re.findall(r'^#define (CONFIG_\w+) (.+)$', paths['kernel_autoconf'].read_text(), re.M))
    expected = {(k + '_MODULE' if v == 'm' else k): ('1' if v in ('m', 'y') else v)
                for k, v in actual.items() if v != 'n'}
    if macros != expected:
        raise ValueError('Compiled GKI autoconf does not match .config')
    release = paths['kernel_release'].read_text().strip()
    if not release.startswith('6.18.32') or any(c.isspace() for c in release):
        raise ValueError('FastRPC requires the compiled 6.18.32 kernel release')
    symbols = exports([paths['kernel_symvers'], paths['soc_symvers']])
    missing = sorted(set(spec['required_exports']) - symbols.keys())
    if missing:
        raise ValueError('FastRPC real dependency exports missing: ' + ', '.join(missing))
    # Only evaluated dependency options are emitted, with actual y/m values.
    # All kernel options retain the compiled GKI values; no general force header.
    header = ['/* FastRPC evaluated dependency config only. */']
    for option in DEPENDENCY_CONFIG:
        key = 'CONFIG_' + option
        if actual.get(key, 'n') != 'n':
            continue
        value = vendor.get(key, 'n')
        if value in ('y', 'm'):
            header.append('#define ' + key + ('_MODULE' if value == 'm' else '') + ' 1')
    return paths, {'input_files': {name: {'path': str(path), 'sha256': digest(path)}
                                  for name, path in paths.items()},
                   'kernel_release': release, 'dependency_exports': {key: symbols[key]
                                  for key in spec['required_exports']}}, '\n'.join(header) + '\n'


def build_command(build_root, source, jobs):
    if not 1 <= jobs <= 4:
        raise ValueError('FastRPC jobs must be between one and four')
    root = Path(build_root).resolve() / 'k618'
    source = Path(source).resolve()
    # Kbuild treats paths as Make syntax; shell quoting alone is insufficient.
    if any(not re.fullmatch(r'[/A-Za-z0-9_.+-]+', str(p)) for p in (root, source)):
        raise ValueError('FastRPC Kbuild paths contain unsupported characters')
    return ['make', '-C', str(root / 'ws/common'), 'O=' + str(root / 'out-gki'),
            'M=' + str(source), 'ARCH=arm64', 'LLVM=1', 'LLVM_IAS=1', '-j' + str(jobs), 'W=1',
            'KBUILD_EXTRA_SYMBOLS=' + str(root / 'soc/Module.symvers'),
            'NOSTDINC_FLAGS=-nostdinc -I' + str(source / 'include') + ' -I' + str(source / 'include/uapi')
            + ' -I' + str(root / 'soc/include') + ' -I' + str(root / 'soc/include/uapi'),
            'KCFLAGS=-include ' + str(source / 'dependency-config.h') + ' -Werror',
            'KBUILD_MODPOST_WARN=', 'KBUILD_MODPOST_NOFINAL=', 'modules']


def build_env(build_root):
    root = Path(build_root).resolve() / 'k618/ws'
    keep = ('HOME', 'USER', 'LOGNAME', 'TMPDIR', 'LANG', 'LC_ALL', 'SOURCE_DATE_EPOCH')
    env = {key: os.environ[key] for key in keep if key in os.environ}
    bins = [root / CLANG, root / 'prebuilts/kernel-build-tools/linux_musl-x86/bin',
            root / 'prebuilts/build-tools/linux-x86/bin', root / 'prebuilts/clang-tools/linux-x86/bin',
            root / 'prebuilts/rust-toolchain/linux-x86/1.91.1.p3/bin']
    env.update(PATH=os.pathsep.join(map(str, bins)) + ':/usr/bin:/bin',
               KBUILD_GENDWARFKSYMS_STABLE='1', KBUILD_BUILD_HOST='build-host',
               KBUILD_BUILD_USER='build-user', KBUILD_BUILD_VERSION='1')
    return env


def output_identity(path, release):
    """Read ELF sections; an identity observation never resolves the blockers."""
    data = regular(path).read_bytes()
    if (len(data) < 64 or data[:7] != b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<HH', data, 16) != (1, 183)):
        raise ValueError('FastRPC output must be ELF64 little-endian AArch64 ET_REL')
    offset = struct.unpack_from('<Q', data, 40)[0]
    size, count, index = struct.unpack_from('<HHH', data, 58)
    if size != 64 or not count or index >= count or offset + count * size > len(data):
        raise ValueError('Invalid FastRPC ELF section table')
    sections = [struct.unpack_from('<IIQQQQIIQQ', data, offset + i * size) for i in range(count)]
    strings = sections[index]
    if strings[1] != 3 or not strings[5] or strings[4] + strings[5] > len(data):
        raise ValueError('Invalid FastRPC section strings')
    names = data[strings[4]:strings[4] + strings[5]]
    if not names.endswith(b'\0'):
        raise ValueError('Unterminated FastRPC section strings')
    found = {}
    for section in sections[1:]:
        if section[0] >= len(names) or (section[1] != 8 and section[4] + section[5] > len(data)):
            raise ValueError('Invalid FastRPC section bounds')
        name = names[section[0]:].split(b'\0', 1)[0].decode()
        if name in found:
            raise ValueError('Duplicate FastRPC ELF section: ' + name)
        found[name] = data[section[4]:section[4] + section[5]]
    if not all(found.get(name) for name in ('.modinfo', '.gnu.linkonce.this_module', '.symtab')):
        raise ValueError('Missing real module metadata/symbol sections')
    info = {}
    for field in found['.modinfo'].split(b'\0'):
        if b'=' in field:
            key, value = field.decode().split('=', 1)
            info.setdefault(key, []).append(value)
    version = info.get('vermagic', [])
    if len(version) != 1 or not version[0].split() or version[0].split()[0] != release:
        raise ValueError('FastRPC output vermagic differs from compiled GKI release')
    if info.get('name') != ['frpc_adsprpc'] or len(info.get('depends', [])) != 1:
        raise ValueError('Wrong FastRPC module identity/dependency metadata')
    if not any('Cqcom,msm-fastrpc-rpmsg' in alias for alias in info.get('alias', [])):
        raise ValueError('Missing actual downstream RPMSG compatible alias')
    return {'path': str(path), 'sha256': digest(path), 'bytes': len(data), 'modinfo': info,
            'architecture': 'ELF64-little-AArch64-ET_REL', 'coverage_eligible': False}


def diagnose(build_root, integration=INTEGRATION, jobs=4):
    if Path(build_root).is_symlink():
        raise ValueError('Refusing a symlink FastRPC diagnostic root')
    root = Path(build_root).resolve()
    attempts = root / 'k618/fastrpc-attempts'
    attempts.mkdir(parents=True, exist_ok=True)
    attempt = Path(tempfile.mkdtemp(prefix='attempt-', dir=attempts))
    receipt, log = attempt / 'result.json', attempt / 'build.log'
    result = {'schema': 1, 'module': MODULE, 'status': 'preparation-failed',
              'attempt': str(attempt), 'module_compiled': False, 'coverage_eligible': False,
              'harmonyos7_runtime_verified': False, 'secure_world_verified': False,
              'make_exit_code': None, 'make_invoked': False, 'tool_sha256': digest(__file__)}
    rc = 2
    try:
        if os.environ.get('K618_LIMITS_VERIFIED') != '1':
            raise ValueError('FastRPC diagnostic requires the existing verified resource boundary (K618_LIMITS_VERIFIED=1)')
        source = attempt / 'source'
        result['source'] = materialize(source, integration)
        paths, inputs, header = validate_inputs(root)
        result['inputs'] = inputs
        (source / 'dependency-config.h').write_text(header)
        observed = dict(result['source']['generated_files'])
        observed['dependency-config.h'] = digest(source / 'dependency-config.h')
        result['build_inputs'] = observed
        command = build_command(root, source, jobs)
        result['command'] = command
        result['make_invoked'] = True
        with log.open('wb') as stream:
            completed = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                       env=build_env(root), check=False)
        result['make_exit_code'] = completed.returncode
        rc = completed.returncode if completed.returncode > 0 else 2
        if completed.returncode != 0:
            raise ValueError('FastRPC Kbuild/modpost failed with exit ' + str(completed.returncode))
        # Verify source/config/symbol state before describing a compiler result.
        for name, expected in observed.items():
            if digest(regular(source / name)) != expected:
                raise ValueError('FastRPC build input changed: ' + name)
        for item in inputs['input_files'].values():
            if digest(regular(item['path'])) != item['sha256']:
                raise ValueError('FastRPC compiled prerequisite changed: ' + item['path'])
        outputs = list(source.rglob('*.ko'))
        if outputs != [source / MODULE]:
            raise ValueError('FastRPC output set must contain only exact ' + MODULE)
        result['output_identity'] = output_identity(source / MODULE, inputs['kernel_release'])
        result['module_compiled'] = True
        result['status'] = 'compiled-diagnostic-blocked-unsafe'
        result['error'] = 'Compiler success does not resolve the recorded memory-ownership blockers'
    except (OSError, ValueError, KeyError, UnicodeError, struct.error, subprocess.SubprocessError) as error:
        result['error'] = str(error)
        if result['make_invoked']:
            result['status'] = 'compiler-diagnostic-failed'
    if log.exists():
        result['build_log'] = {'path': str(log), 'sha256': digest(log), 'bytes': log.stat().st_size}
    # Failed modpost may leave intermediate files. Inventory them for diagnosis
    # without describing any of them as a completed/publishable module.
    result['candidate_outputs'] = [{'path': str(p), 'sha256': digest(p), 'bytes': p.stat().st_size}
                                   for p in sorted(attempt.rglob('*.ko'))
                                   if p.is_file() and not p.is_symlink()]
    write_json(receipt, result)
    return rc, result, receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    check = sub.add_parser('source-check')
    check.add_argument('--references')
    check.add_argument('--target-dtb')
    check.add_argument('--receipt', required=True)
    stage = sub.add_parser('prepare')
    stage.add_argument('--destination', required=True)
    run = sub.add_parser('diagnose')
    run.add_argument('--build-root', required=True)
    run.add_argument('--jobs', type=int, default=4)
    for command in (check, stage, run):
        command.add_argument('--integration', default=str(INTEGRATION))
    args = vars(parser.parse_args())
    action = args.pop('action')
    receipt = args.get('receipt')
    try:
        if action == 'source-check':
            receipt = args.pop('receipt')
            result = source_check(**args)
            write_json(receipt, result)
        elif action == 'prepare':
            result = materialize(**args)
        else:
            rc, result, receipt = diagnose(**args)
            print(json.dumps({'status': result['status'], 'receipt': str(receipt),
                              'error': result.get('error')}, sort_keys=True))
            return rc
        print(json.dumps({key: result[key] for key in ('status', 'module', 'coverage_eligible')}, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        if action == 'source-check' and receipt:
            write_json(receipt, {'schema': 1, 'module': MODULE, 'status': 'source-check-failed',
                                'error': str(error), 'module_compiled': False,
                                'coverage_eligible': False, 'harmonyos7_runtime_verified': False})
        print('ERROR: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
