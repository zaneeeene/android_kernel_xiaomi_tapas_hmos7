#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build/run a disposable QEMU ARM64 native-interface test, never a phone image."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
STACK = ROOT / 'patches/linux-6.18'
SELFTEST = ROOT / 'tests/native/access-token-selftest.c'
HDF_SELFTEST = ROOT / 'tests/native/hdf-selftest.c'
VM_INIT = ROOT / 'tests/native/vm-init.c'
_pdr_spec = importlib.util.spec_from_file_location('native_vm_pdr_source', ROOT / 'tools/pdr_build.py')
pdr = importlib.util.module_from_spec(_pdr_spec)
_pdr_spec.loader.exec_module(pdr)
PROVIDER_ROOTS = {'ack': 'build/k618/ws/common', 'soc': 'build/k618/soc'}
PROVIDER_FILES = (*pdr.FILES, pdr.DEFAULT_RECEIPT)
PROVIDER_BUNDLE_FILES = tuple('provider-evidence/' + provider + '/' + name
                              for provider in PROVIDER_ROOTS for name in PROVIDER_FILES)
PDR_MANIFEST_FILES = ('manifest.json', '0001-pdr-service-lookup-ack-6.18.patch',
                     '0001-pdr-service-lookup-soc-6.18.patch')
PREFIX = 'HMOS_NATIVE_VM_V1 '
SCOPE = 'disposable-qemu-native-uapi-runtime-only'
SELFTEST_PASS = ('PASS: token values, fork inheritance/reset, denied mutation, '
                 'real permission bitmap, Binder features')
SELFTEST_ABI_PASS = ('PASS: donor 32/40-byte and legacy 16/24-byte Binder replies, '
                     'reserved zeros, honest SPM unsupported')
HDF_SELFTEST_PASS = ('PASS: HDF real manager SBuf enumeration, vnode listener '
                     'lifecycle, bounded ioctl errors')
REQUIRED_CONFIG = ('ARM64', 'OF', 'ARM_PSCI_FW', 'BLK_DEV_INITRD', 'BINFMT_ELF',
                   'PROC_FS', 'SYSFS', 'TMPFS', 'SERIAL_AMBA_PL011',
                   'SERIAL_AMBA_PL011_CONSOLE', 'SECURITY_SELINUX',
                   'SECURITY_SELINUX_DEVELOP')
MAX_LOG_BYTES = 8 << 20
ARTIFACT_NAMES = ('Image', '.config', '.hmos-native-stack.json', 'vm-init.c',
                  'access-token-selftest.c', 'hdf-selftest.c', 'init',
                  'access-token-selftest', 'hdf-selftest', 'initramfs.cpio')
ARTIFACT_NAMES += PROVIDER_BUNDLE_FILES + tuple('common-provider/' + name for name in PDR_MANIFEST_FILES)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def regular(path):
    path = Path(path).absolute()
    if path.is_symlink() or not path.is_file():
        raise ValueError('Expected an explicit regular file: ' + str(path))
    return path


def new_output(path):
    path = Path(path).absolute()
    if path.exists() or path.is_symlink() or not path.parent.is_dir():
        raise ValueError('Output must be absent and its parent must exist: ' + str(path))
    path.mkdir(mode=0o700)
    return path


def require_disposable(accepted):
    if not accepted:
        raise ValueError('Pass --disposable-test-kernel for this VM-only mutation test')


def kernel_image(path):
    path = regular(path)
    with path.open('rb') as stream:
        header = stream.read(64)
    if len(header) != 64 or header[56:60] != b'ARM\x64':
        raise ValueError('Expected an uncompressed ARM64 Linux Image header')
    return {'machine': 'aarch64', 'bytes': path.stat().st_size, 'sha256': digest(path)}


def static_aarch64(path):
    data = regular(path).read_bytes()
    if (len(data) < 64 or data[:7] != b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<HH', data, 16) != (2, 183)):
        raise ValueError('Guest executable must be static AArch64 ELF64 ET_EXEC')
    offset = struct.unpack_from('<Q', data, 32)[0]
    size, count = struct.unpack_from('<HH', data, 54)
    if size < 56 or not 0 < count <= 1024 or offset + size * count > len(data):
        raise ValueError('Invalid guest ELF program-header extent')
    kinds = [struct.unpack_from('<I', data, offset + index * size)[0] for index in range(count)]
    if 2 in kinds or 3 in kinds:
        raise ValueError('Guest ELF has a dynamic segment or interpreter; require -static -no-pie')
    return {'machine': 'aarch64', 'static': True, 'bytes': len(data), 'sha256': digest(path)}


def provider_requirement():
    _, identity = pdr.load_manifest()
    return {'manifest': 'patches/pdr/manifest.json', 'sha256': identity}


def provider_tree(root, relative):
    root = pdr.directory(root)
    for part in relative.split('/'):
        root = root / part
        if root.is_symlink():
            raise ValueError('Provider evidence contains a symlink component')
    return pdr.directory(root)


def verify_provider_evidence(root, bundle=False):
    """Validate both complete source receipts/snapshots, not PDR runtime."""
    root = pdr.directory(root)
    selected, identity = pdr.load_manifest()
    captured, captured_identity = pdr.load_manifest(root / 'common-provider')
    if captured_identity != identity or captured != selected:
        raise ValueError('Provider artifact manifest differs from current selected source port')
    providers = {}
    for provider, relative in PROVIDER_ROOTS.items():
        tree = provider_tree(root, 'provider-evidence/' + provider if bundle else relative)
        record = pdr.verify_source(provider, tree)
        providers[provider] = {'receipt_sha256': digest(tree / pdr.DEFAULT_RECEIPT),
                               'source_identity': record['source_identity'],
                               'files': record['verified_after_files']}
    return {'manifest_sha256': identity, 'preparation_tool_sha256': pdr.digest(pdr.__file__),
            'scope': pdr.SCOPE, 'providers': providers,
            'kernel_compile_verified': False, 'module_crc_closure_verified': False,
            'physical_runtime_verified': False}


def copy_provider_evidence(source, destination):
    source, destination = Path(source).absolute(), Path(destination).absolute()
    for provider, relative in PROVIDER_ROOTS.items():
        for name in PROVIDER_FILES:
            target = destination / 'provider-evidence' / provider / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(regular(source / relative / name), target)
    (destination / 'common-provider').mkdir()
    for name in PDR_MANIFEST_FILES:
        shutil.copyfile(pdr.regular(source / 'common-provider' / name), destination / 'common-provider' / name)


def verify_native(config, receipt, stack=STACK):
    spec = importlib.util.spec_from_file_location('native_vm_kernel_stack', ROOT / 'tools/kernel_stack.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    record, identity = module.load_stack(stack)
    module.verify_config(config, stack)
    marker = json.loads(regular(receipt).read_text())
    requirement = record.get('required_common_provider')
    if requirement != provider_requirement():
        raise ValueError('Current native stack lacks matching common provider requirement')
    observed = [{key: patch.get(key) for key in ('path', 'sha256')}
                for patch in marker.get('patches', [])]
    if (marker.get('schema') != 1 or marker.get('stack_sha256') != identity
            or marker.get('base_ack_commit') != record['base_ack_commit']
            or marker.get('required_common_provider') != requirement
            or marker.get('common_provider_source_verified') is not False
            or observed != record['patches']
            or any(patch.get('outcome') not in ('applied', 'already-applied')
                   for patch in marker.get('patches', []))):
        raise ValueError('Native stack receipt differs from the reviewed current stack')
    lines = set(regular(config).read_text().splitlines())
    for symbol in REQUIRED_CONFIG:
        if 'CONFIG_' + symbol + '=y' not in lines:
            raise ValueError('VM requires built-in CONFIG_' + symbol + '=y; kernel config is not changed')
    devices = next((line.split('=', 1)[1].strip('"').split(',') for line in lines
                    if line.startswith('CONFIG_ANDROID_BINDER_DEVICES=')), [])
    if 'binder' not in devices:
        raise ValueError('VM requires binder in CONFIG_ANDROID_BINDER_DEVICES')
    binder_backend = 'binderfs' if 'CONFIG_ANDROID_BINDERFS=y' in lines else 'misc'
    if 'CONFIG_CMDLINE_FORCE=y' in lines:
        raise ValueError('Forced kernel command line would override disposable VM boot controls')
    return {'stack_sha256': identity, 'base_ack_commit': record['base_ack_commit'],
            'config_sha256': digest(config), 'receipt_sha256': digest(receipt),
            'binder_device_backend': binder_backend,
            'required_common_provider': requirement,
            'policy': 'enforcing=0; permissive disposable VM; no SELinux policy loaded',
            'kernel_config_modified': False}


def pack_newc(entries):
    """Build a deterministic newc archive in memory; never create host device nodes."""
    output = bytearray()
    seen = set()
    for inode, entry in enumerate([*entries, {'name': 'TRAILER!!!', 'mode': 0}], 1):
        name = entry['name']
        if (name in seen or (name != 'TRAILER!!!' and
                (not re.fullmatch(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', name)
                 or any(part in ('.', '..') for part in name.split('/'))))):
            raise ValueError('Unsafe or duplicate initramfs entry: ' + name)
        if name == 'TRAILER!!!' and inode != len(entries) + 1:
            raise ValueError('Reserved cpio trailer name')
        seen.add(name)
        payload = entry.get('data', b'')
        mode = entry['mode']
        if not isinstance(payload, bytes) or len(payload) > 64 << 20:
            raise ValueError('Initramfs entry data exceeds its bound')
        if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR, stat.S_IFCHR):
            raise ValueError('Unsupported initramfs file type')
        if stat.S_IFMT(mode) != stat.S_IFREG and payload:
            raise ValueError('Only regular initramfs files can contain data')
        encoded = name.encode('ascii') + b'\0'
        fields = (inode, mode, 0, 0, 2 if stat.S_ISDIR(mode) else 1, 0,
                  len(payload), 0, 0, entry.get('rdevmajor', 0),
                  entry.get('rdevminor', 0), len(encoded), 0)
        if any(not isinstance(value, int) or not 0 <= value <= 0xffffffff for value in fields):
            raise ValueError('Invalid newc field')
        output.extend(b'070701' + ''.join(f'{value:08x}' for value in fields).encode('ascii'))
        output.extend(encoded)
        output.extend(b'\0' * (-len(output) % 4))
        output.extend(payload)
        output.extend(b'\0' * (-len(output) % 4))
    output.extend(b'\0' * (-len(output) % 512))
    return bytes(output)


def initramfs(init, selftest, hdf_selftest, nonce):
    if not re.fullmatch('[0-9a-f]{32}', nonce):
        raise ValueError('Invalid VM run nonce')
    entries = [{'name': name, 'mode': stat.S_IFDIR | mode}
               for name, mode in [('dev', 0o755), ('proc', 0o555),
                                  ('sys', 0o555), ('tmp', 0o1777)]]
    entries.extend([
        {'name': 'dev/console', 'mode': stat.S_IFCHR | 0o600, 'rdevmajor': 5, 'rdevminor': 1},
        {'name': 'dev/null', 'mode': stat.S_IFCHR | 0o600, 'rdevmajor': 1, 'rdevminor': 3},
        {'name': 'hmos-vm-only', 'mode': stat.S_IFREG | 0o400, 'data': (nonce + '\n').encode()},
        {'name': 'init', 'mode': stat.S_IFREG | 0o755, 'data': Path(init).read_bytes()},
        {'name': 'access-token-selftest', 'mode': stat.S_IFREG | 0o755,
         'data': Path(selftest).read_bytes()},
        {'name': 'hdf-selftest', 'mode': stat.S_IFREG | 0o755,
         'data': Path(hdf_selftest).read_bytes()},
    ])
    return pack_newc(entries)


def tool_path(name):
    path = shutil.which(str(name))
    if not path:
        raise ValueError('Required host tool is missing: ' + str(name))
    return str(Path(path).absolute())


def prepare(kernel, config, stack_receipt, uapi_include, output,
            cc='aarch64-linux-gnu-gcc', disposable=False, provider_evidence_root=None):
    require_disposable(disposable)
    image = kernel_image(kernel)
    native = verify_native(config, stack_receipt)
    if provider_evidence_root is None:
        raise ValueError('Native VM requires both actual common provider source receipts and snapshots')
    providers = verify_provider_evidence(provider_evidence_root)
    compiler = tool_path(cc)
    uapi = Path(uapi_include).absolute()
    headers = ['linux/access_tokenid.h', 'linux/android/binder.h', 'linux/magic.h']
    header_hashes = {name: digest(regular(uapi / name)) for name in headers}
    destination = new_output(output)
    nonce = secrets.token_hex(16)
    for source, name in [(kernel, 'Image'), (config, '.config'),
                         (stack_receipt, '.hmos-native-stack.json'),
                         (VM_INIT, 'vm-init.c'), (SELFTEST, 'access-token-selftest.c'),
                         (HDF_SELFTEST, 'hdf-selftest.c')]:
        shutil.copyfile(regular(source), destination / name)
    copy_provider_evidence(provider_evidence_root, destination)
    if verify_provider_evidence(destination, bundle=True) != providers:
        raise ValueError('Provider evidence changed while copying')
    # Recheck copied inputs so the receipt describes exactly the selected bytes.
    if (digest(destination / 'Image') != image['sha256']
            or digest(destination / '.config') != native['config_sha256']
            or digest(destination / '.hmos-native-stack.json') != native['receipt_sha256']):
        raise ValueError('Selected kernel input changed while copying')
    verify_native(destination / '.config', destination / '.hmos-native-stack.json')
    flags = ['-static', '-no-pie', '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror']
    commands = [
        [compiler, *flags, '-I', str(uapi), '-DHMOS_VM_NONCE="' + nonce + '"',
         '-DHMOS_VM_BINDERFS=' + ('1' if native['binder_device_backend'] == 'binderfs' else '0'),
         str(destination / 'vm-init.c'), '-o', str(destination / 'init')],
        [compiler, *flags, '-I', str(uapi), str(destination / 'access-token-selftest.c'),
         '-o', str(destination / 'access-token-selftest')],
        [compiler, *flags, '-DHMOS_VM_NONCE="' + nonce + '"',
         str(destination / 'hdf-selftest.c'), '-o', str(destination / 'hdf-selftest')],
    ]
    with (destination / 'compile.log').open('xb') as log:
        version = subprocess.run([compiler, '--version'], check=True, capture_output=True,
                                 timeout=15).stdout.decode('utf-8', 'replace')
        for command in commands:
            subprocess.run(command, check=True, stdin=subprocess.DEVNULL,
                           stdout=log, stderr=subprocess.STDOUT, timeout=120)
    if any(digest(regular(uapi / name)) != header_hashes[name] for name in headers):
        raise ValueError('Selected native UAPI headers changed while compiling')
    executables = {name: static_aarch64(destination / name)
                   for name in ('init', 'access-token-selftest', 'hdf-selftest')}
    (destination / 'initramfs.cpio').write_bytes(initramfs(destination / 'init',
                                                       destination / 'access-token-selftest',
                                                       destination / 'hdf-selftest', nonce))
    receipt = {'schema': 1, 'scope': SCOPE, 'status': 'prepared-not-run', 'nonce': nonce,
               'disposable_test_kernel_acknowledged': True, 'kernel': image,
               'native_stack': native, 'provider_source_evidence': providers,
               'compiler': compiler, 'compiler_version': version,
               'compile_commands': commands, 'uapi_headers': header_hashes,
               'guest_executables': executables,
               'files': {name: digest(destination / name) for name in ARTIFACT_NAMES},
               'native_runtime_test_passed': False, 'harmonyos7_abi_verified': False,
               'hdf_core_test_passed': False,
               'harmonyos7_boot_verified': False, 'physical_tapas_tested': False,
               'selinux_enforcement_tested': False}
    (destination / 'prepare.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def verify_bundle(bundle):
    bundle = Path(bundle).absolute()
    receipt = json.loads(regular(bundle / 'prepare.json').read_text())
    if (receipt.get('schema') != 1 or receipt.get('scope') != SCOPE
            or receipt.get('status') != 'prepared-not-run'
            or receipt.get('disposable_test_kernel_acknowledged') is not True
            or not re.fullmatch('[0-9a-f]{32}', receipt.get('nonce', ''))
            or set(receipt.get('files', {})) != set(ARTIFACT_NAMES)):
        raise ValueError('Invalid or incomplete disposable VM bundle receipt')
    for name in ARTIFACT_NAMES:
        if digest(regular(bundle / name)) != receipt['files'][name]:
            raise ValueError('VM artifact changed after preparation: ' + name)
    kernel_image(bundle / 'Image')
    native = verify_native(bundle / '.config', bundle / '.hmos-native-stack.json')
    if receipt.get('native_stack') != native:
        raise ValueError('VM preparation metadata differs from the selected native configuration')
    providers = verify_provider_evidence(bundle, bundle=True)
    if receipt.get('provider_source_evidence') != providers:
        raise ValueError('Prepared VM provider evidence metadata is missing or inconsistent')
    for name in ('init', 'access-token-selftest', 'hdf-selftest'):
        static_aarch64(bundle / name)
    expected = initramfs(bundle / 'init', bundle / 'access-token-selftest',
                        bundle / 'hdf-selftest', receipt['nonce'])
    if (bundle / 'initramfs.cpio').read_bytes() != expected:
        raise ValueError('VM initramfs differs from its verified guest executables')
    return receipt


def qemu_command(qemu, bundle):
    bundle = Path(bundle).absolute()
    bootargs = ('console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init '
                'panic=-1 oops=panic loglevel=7 enforcing=0 hmos.disposable_vm=1')
    return [str(qemu), '-M', 'virt', '-cpu', 'cortex-a57', '-accel', 'tcg',
            '-m', '1024', '-smp', '2', '-nographic', '-nodefaults', '-no-reboot',
            '-monitor', 'none', '-serial', 'stdio', '-nic', 'none',
            '-kernel', str(bundle / 'Image'), '-initrd', str(bundle / 'initramfs.cpio'),
            '-append', bootargs]


def analyze_result(log, nonce, returncode, timed_out=False, log_limit=False):
    if not re.fullmatch('[0-9a-f]{32}', nonce):
        raise ValueError('Invalid VM run nonce')
    lines = log.decode('utf-8', 'replace').replace('\r\n', '\n').splitlines()
    start = PREFIX + f'START nonce={nonce} machine=aarch64 policy=permissive-vm-only'
    token_child = PREFIX + f'TOKEN_CHILD_PASS nonce={nonce} child_exit=0'
    hdf_child = PREFIX + f'HDF_CHILD_PASS nonce={nonce} child_exit=0'
    passed = PREFIX + f'PASS nonce={nonce} child_exit=0 machine=aarch64 policy=permissive-vm-only'
    poweroff = PREFIX + f'POWEROFF nonce={nonce}'
    failures = []
    if timed_out:
        failures.append('qemu-timeout')
    if log_limit:
        failures.append('qemu-log-limit')
    if returncode != 0:
        failures.append('qemu-exit-not-zero')
    for label, marker in [('start', start), ('selftest-pass', SELFTEST_PASS),
                          ('selftest-abi-pass', SELFTEST_ABI_PASS),
                          ('token-child-pass', token_child),
                          ('hdf-selftest-pass', HDF_SELFTEST_PASS),
                          ('hdf-child-pass', hdf_child),
                          ('child-pass', passed), ('poweroff', poweroff)]:
        if lines.count(marker) != 1:
            failures.append('missing-or-duplicate-' + label)
    if not failures:
        positions = [lines.index(marker) for marker in
                     (start, SELFTEST_PASS, SELFTEST_ABI_PASS, token_child,
                      HDF_SELFTEST_PASS, hdf_child, passed, poweroff)]
        if positions != sorted(positions):
            failures.append('guest-markers-out-of-order')
    if [line for line in lines if line.startswith(PREFIX)] != [start, token_child, hdf_child, passed, poweroff]:
        failures.append('unexpected-guest-protocol-marker')
    powerdown = [index for index, line in enumerate(lines) if 'reboot: Power down' in line]
    if not powerdown or (poweroff in lines and max(powerdown) <= lines.index(poweroff)):
        failures.append('missing-kernel-powerdown-after-guest')
    bad = ('Kernel panic', 'Oops:', 'BUG:', 'Unable to handle kernel', PREFIX + 'FAIL')
    if any(any(term in line for term in bad) for line in lines):
        failures.append('guest-failure-or-kernel-panic')
    return {'native_runtime_test_passed': not failures,
            'token_binder_child_exit_zero': lines.count(token_child) == 1,
            'hdf_child_exit_zero': lines.count(hdf_child) == 1,
            'hdf_core_test_passed': not failures,
            'failures': failures,
            'qemu_returncode': returncode, 'timed_out': timed_out,
            'log_limit_exceeded': log_limit}


def run(bundle, output, qemu='qemu-system-aarch64', timeout=180, disposable=False):
    require_disposable(disposable)
    if not 10 <= timeout <= 600:
        raise ValueError('VM timeout must be between 10 and 600 seconds')
    prepared = verify_bundle(bundle)
    executable = tool_path(qemu)
    destination = new_output(output)
    command = qemu_command(executable, bundle)
    logfile = destination / 'console.log'
    timed_out, log_limit = False, False
    started = time.monotonic()
    with logfile.open('xb') as log:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while process.poll() is None:
                timed_out = time.monotonic() - started >= timeout
                log_limit = logfile.stat().st_size > MAX_LOG_BYTES
                if timed_out or log_limit:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    break
                time.sleep(0.1)
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            returncode = process.wait()
    log_limit |= logfile.stat().st_size > MAX_LOG_BYTES
    with logfile.open('rb') as stream:
        captured = stream.read(MAX_LOG_BYTES + 1)
    outcome = analyze_result(captured, prepared['nonce'], returncode, timed_out, log_limit)
    receipt = {'schema': 1, 'scope': SCOPE,
               'status': 'passed' if outcome['native_runtime_test_passed'] else 'failed',
               **outcome, 'qemu_command': command, 'timeout_seconds': timeout,
               'elapsed_seconds': round(time.monotonic() - started, 3),
               'nonce': prepared['nonce'], 'prepare_receipt_sha256': digest(Path(bundle) / 'prepare.json'),
               'artifact_sha256': prepared['files'], 'console_log_sha256': digest(logfile),
               'provider_source_evidence': prepared['provider_source_evidence'],
               'console_log_bytes': logfile.stat().st_size,
               'kernel_config_modified': False, 'guest_policy': 'permissive-vm-only; no policy loaded',
               'selinux_enforcement_tested': False, 'physical_tapas_tested': False,
               'harmonyos7_abi_verified': False, 'harmonyos7_boot_verified': False,
               'hdf_queued_system_events_tested': False, 'hdf_pm_completion_tested': False,
               'binder_cross_process_identity_verified': False, 'drivers_verified': False}
    (destination / 'result.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    build = actions.add_parser('prepare', help='Compile ARM64 guests and make a fresh initramfs bundle')
    for name in ('kernel', 'config', 'stack-receipt', 'uapi-include', 'output'):
        build.add_argument('--' + name, required=True, type=Path)
    build.add_argument('--cc', default='aarch64-linux-gnu-gcc')
    build.add_argument('--provider-evidence-root', type=Path, required=True)
    execute = actions.add_parser('run', help='Boot the selected native kernel in disposable QEMU')
    execute.add_argument('--bundle', required=True, type=Path)
    execute.add_argument('--output', required=True, type=Path)
    execute.add_argument('--qemu', default='qemu-system-aarch64')
    execute.add_argument('--timeout', type=int, default=180)
    for action in (build, execute):
        action.add_argument('--disposable-test-kernel', action='store_true', required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == 'prepare':
            result = prepare(args.kernel, args.config, args.stack_receipt,
                             args.uapi_include, args.output, args.cc, args.disposable_test_kernel,
                             args.provider_evidence_root)
        else:
            result = run(args.bundle, args.output, args.qemu, args.timeout, args.disposable_test_kernel)
        print(json.dumps(result, indent=2))
        return 0 if result['status'] in ('prepared-not-run', 'passed') else 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print('native VM failed: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
