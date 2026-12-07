#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tapas development tooling. Never flashes or claims a completed HMOS7 port."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SUB = ROOT / 'kernel/sm6225'
PROFILE = ROOT / 'profiles/xiaomi/tapas'
MARKER = 'Pinned upstream input reconstruction\n'


def native_stack_tools():
    name = '_tapas_native_stack'
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / 'tools/kernel_stack.py')
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def read_json(path):
    return json.loads(Path(path).read_text())


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def command(args, **kw):
    return subprocess.run([str(x) for x in args], check=True,
                          text=True, capture_output=True, **kw).stdout.strip()


def emit(value):
    print(json.dumps(value, indent=2, sort_keys=True))


def check():
    lock = read_json(ROOT / 'sources.lock.json')
    profile = read_json(PROFILE / 'device.json')
    matrix = read_json(PROFILE / 'drivers.json')
    reqs = read_json(ROOT / 'porting/hmos7/requirements.json')
    if profile['codename'] != 'tapas' or profile['target'] != {'product': 'HarmonyOS', 'major': 7}:
        raise ValueError('Device/product target drifted from requirements')
    if lock['target'] != {'device': 'tapas', 'product': 'HarmonyOS', 'major': 7}:
        raise ValueError('Source lock target drift')
    pin = lock['kernel_integration']
    if pin['path'] != 'kernel/sm6225' or not re.fullmatch('[0-9a-f]{40}', pin['commit']):
        raise ValueError('Invalid integration pin')
    head = command(['git', '-C', SUB, 'rev-parse', 'HEAD'])
    if head != pin['commit']:
        raise ValueError('Kernel dependency revision mismatch: ' + head)
    origin = command(['git', '-C', SUB, 'remote', 'get-url', 'origin'])
    if origin.removesuffix('.git') != pin['url'].removesuffix('.git'):
        raise ValueError('Unexpected dependency origin')
    if command(['git', '-C', SUB, 'status', '--porcelain', '--untracked-files=no']):
        raise ValueError('Tracked kernel dependency files are modified')
    upstream = read_json(SUB / 'provenance/input-sources-gate1.json')
    ack = next(x for x in upstream['repositories'] if x['name'] == 'ACK')
    if ack['revision'] != pin['ack_commit']:
        raise ValueError('ACK input pin differs from lock')
    ids = [d['id'] for d in matrix['drivers']]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError('Driver IDs must be present and unique')
    for d in matrix['drivers']:
        if d['source_reference'] is not None and not (SUB / d['source_reference']).exists():
            raise ValueError('Missing upstream driver reference: ' + d['id'])
        if d['harmonyos7_status'] == 'working' and not d['runtime_evidence']:
            raise ValueError('Working driver requires runtime evidence: ' + d['id'])
    if reqs['product'] != 'HarmonyOS' or reqs['major'] != 7:
        raise ValueError('Integration requirements version mismatch')
    stack = ROOT / 'patches/linux-6.18/series.json'
    if stack.exists():
        native_stack_tools().load_stack(stack.parent, pin['ack_commit'])
    return {'scope': 'workspace-consistency-only', 'status': 'passed',
            'kernel_integration_commit': head, 'ack_version': pin['ack_version'],
            'driver_rows': len(ids), 'harmonyos7_boot_verified': reqs['boot_verified']}


def build_root(value):
    raw = Path(value).expanduser()
    if any(part.is_symlink() for part in (raw, *raw.parents)):
        raise ValueError('BUILD_ROOT must not use symlink components')
    p = raw.resolve()
    home = Path.home().resolve()
    if not Path(value).expanduser().is_absolute():
        raise ValueError('BUILD_ROOT must be absolute')
    if p in (Path('/'), Path('/home'), home) or p.is_relative_to(ROOT) or ROOT.is_relative_to(p):
        raise ValueError('BUILD_ROOT must be dedicated and outside this repository')
    if p.is_relative_to(Path('/mnt')) or any(c.isspace() for c in str(p)):
        raise ValueError('Upstream requires a native Linux path without whitespace')
    if p.is_symlink() or (p.exists() and not p.is_dir()):
        raise ValueError('BUILD_ROOT must be a directory')
    if p.exists() and any(p.iterdir()):
        marker = p / '.tapas-k618-upstream'
        if not marker.is_file() or marker.is_symlink() or marker.read_text() != MARKER:
            raise ValueError('Refusing nonempty BUILD_ROOT without exact upstream marker')
    return p


def doctor(value):
    p = build_root(value)
    errors = []
    if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'AMD64'):
        errors.append('Upstream prebuilts require Linux x86-64 (this is ' + platform.machine() + ')')
    for name in ('bash', 'git', 'python3', 'systemd-run', 'make', 'gcc', 'bc', 'bison',
                 'flex', 'rsync', 'cpio', 'lz4', 'zstd', 'modinfo', 'readelf', 'pkg-config'):
        if not shutil.which(name):
            errors.append('Missing host command: ' + name)
    if not Path('/sys/fs/cgroup/cgroup.controllers').exists():
        errors.append('Unified cgroup v2 is required by the upstream wrapper')
    existing = p
    while not existing.exists():
        existing = existing.parent
    free_gib = shutil.disk_usage(existing).free / (1024 ** 3)
    if free_gib < 40:
        errors.append('Less than the project minimum 40 GiB free disk')
    return {'host': platform.platform(), 'machine': platform.machine(),
            'build_root': str(p), 'free_gib': round(free_gib, 2),
            'errors': errors, 'status': 'blocked' if errors else 'passed',
            'scope': 'host-prerequisites; systemd delegation is checked by upstream at execution'}


def input_spec():
    return read_json(SUB / 'provenance/input-sources-gate1.json')


def validate_inputs(root):
    """Check fetched base commits, allowing only the baseline's generated dirty worktrees."""
    root = Path(root).resolve()
    records = []
    for item in input_spec()['repositories']:
        path = root / item['path']
        if not path.resolve().is_relative_to(root) or not path.is_dir():
            raise ValueError('Missing/escaped fetched input: ' + item['name'])
        selector = 'HEAD^{tree}' if item.get('target_tree') else 'HEAD'
        expected = item.get('target_tree', item['revision'])
        observed = command(['git', '-C', path, 'rev-parse', selector])
        if observed != expected:
            raise ValueError('Fetched input pin mismatch: ' + item['name'])
        records.append({'name': item['name'], 'selector': selector, 'identity': observed})
    return records


def build_environment(root):
    keep = ('PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'TERM', 'XDG_RUNTIME_DIR',
            'DBUS_SESSION_BUS_ADDRESS', 'TMPDIR', 'SSH_AUTH_SOCK',
            'https_proxy', 'http_proxy', 'no_proxy', 'HTTPS_PROXY', 'HTTP_PROXY', 'NO_PROXY')
    env = {k: os.environ[k] for k in keep if k in os.environ}
    refs = {x['name']: x['revision'] for x in input_spec()['repositories']}
    epoch = command(['git', '-C', SUB, 'show', '-s', '--format=%ct', 'HEAD'])
    env.update(BUILD_ROOT=str(root), JOBS='4', LANG='C', LC_ALL='C',
               K618_INPUT_SPEC='provenance/input-sources-gate1.json',
               KSU_REF=refs['KernelSU'], SUSFS_REF=refs['SUSFS'],
               SM6225_DAILY='1', SM6225_POWER='1', SOURCE_DATE_EPOCH=epoch,
               KBUILD_BUILD_TIMESTAMP=datetime.fromtimestamp(int(epoch), timezone.utc).strftime('%a %b %d %H:%M:%S UTC %Y'))
    return env


def kernel(action, value, native_abi=False):
    if native_abi and action == 'bootstrap':
        raise ValueError('Bootstrap baseline inputs first; use --native-abi on a compile stage')
    check()
    report = doctor(value)
    if report['errors']:
        emit(report)
        return 2
    root = build_root(value)
    if action != 'bootstrap':
        validate_inputs(root)
    env = build_environment(root)
    actions = {'bootstrap': ['bootstrap', '--only', 'sources'], 'gate4': ['gate4'],
               'vendor-modules': ['vendor-modules'], 'media': ['tapas-media'],
               'audio': ['tapas-audio']}
    project, stack_identity = SUB, None
    if action != 'bootstrap':
        project, stack_identity = native_stack_tools().prepare_overlay(root, native_abi=native_abi)
    scope = 'NEXT-interface-candidate; HarmonyOS7 donor ABI unverified' if native_abi else 'Android-baseline-only'
    print('Building ' + scope, flush=True)
    rc = subprocess.run(['bash', str(project / 'scripts/run-limited.sh'), *actions[action]],
                        cwd=project, env=env, check=False).returncode
    if rc == 0:
        records = validate_inputs(root)
        receipt = {'schema': 1, 'action': action, 'exit_code': rc,
                   'integration_commit': read_json(ROOT / 'sources.lock.json')['kernel_integration']['commit'],
                   'inputs': records, 'scope': scope + '; generated worktree content not authenticated',
                   'native_stack_sha256': stack_identity,
                   'harmonyos7_boot_verified': False}
        (root / (('hmos-native-' if native_abi else 'hmos-baseline-') + action + '.json')).write_text(json.dumps(receipt, indent=2) + '\n')
    return rc


def require_coverage(report):
    if (type(report.get('stock_entries')) is not int or report['stock_entries'] <= 0
            or report.get('missing_count') != 0 or report.get('missing') != []):
        raise ValueError('Final module coverage is incomplete: ' + str(report.get('missing_count', 'unknown')))


def current_coverage(root, name):
    """Recompute reports from final outputs; never trust a previous gate's stale report."""
    with tempfile.TemporaryDirectory(prefix='hmos-coverage-') as tmp:
        output = Path(tmp) / 'coverage.json'
        command([sys.executable, SUB / 'tools/tapas/module_coverage.py',
                 '--stock', SUB / ('provenance/tapas-' + name + '-modules.load'),
                 '--map', SUB / 'provenance/module-name-map-sm6225.json',
                 '--config', root / 'k618/out-gki/.config',
                 '--root', 'gki=' + str(root / 'k618/out-gki'),
                 '--root', 'soc=' + str(root / 'k618/soc'),
                 '--root', 'techpack=' + str(root / 'k618/tpmods'),
                 '--output', output])
        report = read_json(output)
        require_coverage(report)
        return report


def elf_info(path):
    """Bounded ELF header/program-header reading; never load or execute target code."""
    size = Path(path).stat().st_size
    with Path(path).open('rb') as f:
        h = f.read(64)
        if h[:4] != b'\x7fELF':
            return None
        if len(h) < 20 or h[4] not in (1, 2) or h[5] not in (1, 2) or h[6] != 1:
            raise ValueError('Malformed ELF identity: ' + str(path))
        bits = 32 if h[4] == 1 else 64
        endian = '<' if h[5] == 1 else '>'
        if size < (52 if bits == 32 else 64):
            raise ValueError('Truncated ELF header: ' + str(path))
        machine = struct.unpack_from(endian + 'H', h, 18)[0]
        phoff = struct.unpack_from(endian + ('I' if bits == 32 else 'Q'), h, 28 if bits == 32 else 32)[0]
        phsize, phnum = struct.unpack_from(endian + 'HH', h, 42 if bits == 32 else 54)
        expected = 32 if bits == 32 else 56
        if phnum > 1024 or (phnum and (phsize < expected or phsize > 4096 or phoff + phsize * phnum > size)):
            raise ValueError('Unsupported or out-of-bounds ELF program headers: ' + str(path))
        interpreters = []
        for i in range(phnum):
            f.seek(phoff + phsize * i)
            ph = f.read(expected)
            if struct.unpack_from(endian + 'I', ph)[0] != 3:
                continue
            offset = struct.unpack_from(endian + ('I' if bits == 32 else 'Q'), ph, 4 if bits == 32 else 8)[0]
            length = struct.unpack_from(endian + ('I' if bits == 32 else 'Q'), ph, 16 if bits == 32 else 32)[0]
            if length < 1 or length > 4096 or offset + length > size:
                raise ValueError('Out-of-bounds ELF interpreter: ' + str(path))
            f.seek(offset)
            data = f.read(length)
            if not data.endswith(b'\0'):
                raise ValueError('ELF interpreter is not NUL terminated: ' + str(path))
            interpreters.append(data[:-1].decode('utf-8', errors='replace'))
    return {'bits': bits, 'machine': machine, 'endianness': 'little' if endian == '<' else 'big',
            'interpreters': interpreters}


def donor(root, metadata):
    root = Path(root).resolve()
    meta = read_json(metadata)
    if meta.get('product') != 'HarmonyOS' or type(meta.get('major')) is not int or meta['major'] != 7:
        raise ValueError('Metadata must explicitly declare HarmonyOS major 7; no HMOS5 fallback')
    for k in ('build_id', 'source', 'package_path', 'package_sha256'):
        if not isinstance(meta.get(k), str) or not meta[k].strip():
            raise ValueError('Missing donor metadata: ' + k)
    package = Path(meta['package_path'])
    if not package.is_absolute() or not re.fullmatch('[0-9a-f]{64}', meta['package_sha256']):
        raise ValueError('Absolute package path and lowercase SHA-256 required')
    if not package.is_file() or sha256(package) != meta['package_sha256']:
        raise ValueError('Donor package digest mismatch')
    if not root.is_dir():
        raise ValueError('Donor root must be an extracted directory')
    rows, total, skipped, file_count = [], 0, 0, 0
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not (Path(base) / d).is_symlink())
        for name in sorted(files):
            p = Path(base) / name
            if p.is_symlink() or not p.is_file():
                skipped += 1
                continue
            file_count += 1
            if file_count > 100000:
                raise ValueError('Donor file-count budget exceeded')
            size = p.stat().st_size
            if size > 2 * 1024 ** 3:
                raise ValueError('Donor single-file budget exceeded: ' + str(p))
            total += size
            if total > 20 * 1024 ** 3:
                raise ValueError('Donor total-byte budget exceeded')
            info = elf_info(p)
            if info is not None:
                rows.append({'path': p.relative_to(root).as_posix(), 'size': size,
                             'sha256': sha256(p), **info})
    if not rows:
        raise ValueError('No ELF files found in donor root')
    return {'scope': 'static-donor-inventory', 'metadata': meta,
            'version_authority': 'operator-declared; official product evidence still required',
            'package_digest_verified': True, 'extraction_link_verified': False,
            'authenticity_verified': False, 'elfs': rows, 'scanned_files': file_count,
            'scanned_bytes': total, 'skipped_symlinks_or_nonregular': skipped,
            'harmonyos7_compatibility_verified': False}


def audit_kernel(value):
    check()
    root = Path(value).resolve()
    validate_inputs(root)
    out = root / 'k618/out-gki'
    needed = [out / 'arch/arm64/boot/Image', out / '.config', out / 'Module.symvers',
              out / 'include/config/kernel.release', root / 'gate4-coverage.json',
              root / 'gate4-binding-audit.json']
    for p in needed:
        if not p.is_file() or not p.stat().st_size:
            raise ValueError('Missing compiled output/report: ' + str(p))
    release = (out / 'include/config/kernel.release').read_text().strip()
    if not release or any(c.isspace() for c in release):
        raise ValueError('Invalid kernel.release')
    coverage = current_coverage(root, 'vendor-boot')
    vendor_coverage = current_coverage(root, 'vendor-dlkm')
    bindings = read_json(root / 'gate4-binding-audit.json')
    if coverage.get('missing_count') != 0 or coverage.get('missing') != []:
        raise ValueError('First-stage coverage incomplete')
    if bindings.get('status') != 'passed' or bindings.get('failure_count') != 0:
        raise ValueError('DT binding audit not passed')
    config = (out / '.config').read_text().splitlines()
    if 'CONFIG_ARM64=y' not in config or 'CONFIG_MODULES=y' not in config:
        raise ValueError('Expected ARM64 kernel with module support')
    if not shutil.which('modinfo'):
        raise ValueError('Install kmod/modinfo to inspect module vermagic')
    modules, seen = [], set()
    for tree in (out, root / 'k618/soc', root / 'k618/tpmods'):
        if not tree.exists():
            continue
        for p in sorted(tree.rglob('*.ko')):
            resolved = p.resolve()
            if not resolved.is_relative_to(root) or resolved in seen:
                continue
            seen.add(resolved)
            info = elf_info(p)
            if not info or info['bits'] != 64 or info['machine'] != 183 or info['endianness'] != 'little':
                raise ValueError('Unexpected module ELF architecture: ' + str(p))
            vermagic = command(['modinfo', '-F', 'vermagic', p])
            if not vermagic or vermagic.split()[0] != release:
                raise ValueError('Module release mismatch: ' + str(p))
            modules.append({'path': p.relative_to(root).as_posix(), 'sha256': sha256(p), 'vermagic': vermagic})
    if not modules:
        raise ValueError('No rebuilt modules found')
    return {'scope': 'baseline-artifact-audit-not-ABI-closure', 'status': 'passed',
            'kernel_release': release, 'artifacts': [{'path': str(p.relative_to(root)),
            'sha256': sha256(p)} for p in needed], 'modules': modules,
            'final_first_stage_coverage': coverage, 'final_vendor_coverage': vendor_coverage,
            'symbol_crc_closure_verified': False, 'harmonyos7_boot_verified': False,
            'all_drivers_verified': False}


def require_tapas(value):
    if value.strip() != 'tapas':
        raise ValueError('Device is not tapas; refusing to label its evidence as Tapas')


def collect(serial, output):
    if not serial or not shutil.which('adb'):
        raise ValueError('Explicit serial and adb are required')
    destination = Path(output).expanduser().absolute()
    if destination.exists():
        raise ValueError('Evidence output exists; choose a new path')
    base = ['adb', '-s', serial, 'shell']
    require_tapas(command([*base, 'getprop', 'ro.product.device']))
    observations = {}
    probes = {'properties': ['getprop'], 'uname': ['uname', '-a'],
              'partitions': ['ls', '-l', '/dev/block/by-name'],
              'proc_modules': ['cat', '/proc/modules'],
              'proc_cmdline': ['cat', '/proc/cmdline'],
              'proc_mounts': ['cat', '/proc/mounts']}
    for name, args in probes.items():
        result = subprocess.run([*base, *args], check=False, capture_output=True,
                                text=True, timeout=30)
        observations[name] = {'returncode': result.returncode,
                              'stdout': result.stdout, 'stderr': result.stderr}
    # Recheck identity before assigning a device label to the report.
    require_tapas(command([*base, 'getprop', 'ro.product.device']))
    data = {'schema': 1, 'device': 'tapas', 'serial': serial,
            'collected_at': datetime.now(timezone.utc).isoformat(),
            'scope': 'read-only; does not establish HarmonyOS7 support', 'observations': observations}
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('x') as f:
        json.dump(data, f, indent=2)
        f.write('\n')
    return {'evidence_written': str(destination), 'device': 'tapas'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    s = p.add_subparsers(dest='cmd', required=True)
    s.add_parser('check')
    s.add_parser('status')
    d = s.add_parser('doctor'); d.add_argument('--build-root', required=True)
    k = s.add_parser('kernel'); k.add_argument('action', choices=['bootstrap', 'gate4', 'vendor-modules', 'media', 'audio']); k.add_argument('--build-root', required=True); k.add_argument('--native-abi', action='store_true')
    a = s.add_parser('audit-kernel'); a.add_argument('--build-root', required=True)
    d = s.add_parser('donor'); d.add_argument('root'); d.add_argument('--metadata', required=True)
    c = s.add_parser('collect'); c.add_argument('--serial', required=True); c.add_argument('--output', required=True)
    args = p.parse_args()
    try:
        if args.cmd == 'check': emit(check())
        elif args.cmd == 'status':
            emit({'target': 'HarmonyOS 7 / tapas', 'kernel_baseline': '6.18.32',
                  'requirements': read_json(ROOT / 'porting/hmos7/requirements.json'),
                  'drivers': read_json(PROFILE / 'drivers.json')['drivers']})
        elif args.cmd == 'doctor':
            report = doctor(args.build_root); emit(report)
            return 2 if report['errors'] else 0
        elif args.cmd == 'kernel': return kernel(args.action, args.build_root, args.native_abi)
        elif args.cmd == 'donor': emit(donor(args.root, args.metadata))
        elif args.cmd == 'audit-kernel': emit(audit_kernel(args.build_root))
        elif args.cmd == 'collect': emit(collect(args.serial, args.output))
        return 0
    except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as e:
        print('ERROR: ' + str(e), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
