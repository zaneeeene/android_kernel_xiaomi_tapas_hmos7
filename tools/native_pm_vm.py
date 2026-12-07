#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in real HDF PM freezer-cycle test in a separate disposable ARM64 VM.

Requires independently revalidated basic native VM evidence for the identical
Image/config/current stack. Never changes kernel configuration or runs on a
phone. Local receipt consistency is not external build authentication.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('pm_basic_native_vm', ROOT / 'tools/native_vm.py')
vm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vm)

SELFTEST = ROOT / 'tests/native/hdf-pm-selftest.c'
VM_INIT = ROOT / 'tests/native/hdf-pm-init.c'
SCOPE = 'disposable-qemu-hdf-pm-freezer-runtime-only'
PREFIX = 'HMOS_HDF_PM_VM_V1 '
SELFTEST_PASS = ('PASS: HDF PM real queued suspend resize/retry, one token ack, '
                 'async resume; pm_test restored')
REQUIRED_PM_CONFIG = ('SUSPEND', 'SUSPEND_FREEZER', 'FREEZER', 'PM', 'PM_SLEEP',
                      'PM_DEBUG', 'PM_SLEEP_DEBUG')
DISABLED_PM_CONFIG = ('PM_AUTOSLEEP', 'PM_TEST_SUSPEND')
ARTIFACT_NAMES = ('Image', '.config', '.hmos-native-stack.json', 'hdf-pm-init.c',
                  'hdf-pm-selftest.c', 'init', 'hdf-pm-selftest', 'initramfs.cpio')
UNVERIFIED = {'physical_tapas_tested': False, 'drivers_verified': False,
              'harmonyos7_abi_verified': False, 'harmonyos7_boot_verified': False,
              'selinux_enforcement_tested': False,
              'device_or_platform_suspend_tested': False,
              'concurrency_or_multiple_recipient_tested': False,
              'pm_timeout_veto_tested': False}


def require_disposable(accepted):
    if not accepted:
        raise ValueError('Pass --disposable-pm-freezer-test for the separate VM-only PM test')


def verify_pm_config(config):
    """Inspect actual settings; never enable missing debug/freezer options."""
    lines = vm.regular(config).read_text().splitlines()
    for symbol in (*REQUIRED_PM_CONFIG, *DISABLED_PM_CONFIG):
        observed = [line for line in lines if line.startswith('CONFIG_' + symbol + '=')
                    or line == '# CONFIG_' + symbol + ' is not set']
        expected = ('CONFIG_' + symbol + '=y' if symbol in REQUIRED_PM_CONFIG
                    else '# CONFIG_' + symbol + ' is not set')
        if observed != [expected]:
            raise ValueError('PM VM requires exactly ' + expected + '; kernel config is not changed')
    return {'required_builtin': list(REQUIRED_PM_CONFIG),
            'required_disabled': list(DISABLED_PM_CONFIG),
            'config_sha256': vm.digest(config), 'kernel_config_modified': False}


def verify_native(config, stack_receipt):
    native = vm.verify_native(config, stack_receipt)
    pm = verify_pm_config(config)
    return {'native': native, 'pm': pm}


def verify_basic_gate(bundle, run):
    """Recheck the real basic artifacts and reparse its console, not a PASS flag.

    This is a local integrity/consistency check. The enclosing workflow supplies
    same-repository API/source/artifact admission and creates this evidence by
    executing the basic test before the PM steps.
    """
    bundle, run = Path(bundle).absolute(), Path(run).absolute()
    prepared = vm.verify_bundle(bundle)
    result_path = vm.regular(run / 'result.json')
    result = json.loads(result_path.read_text())
    console = vm.regular(run / 'console.log')
    if (result.get('schema') != 1 or result.get('scope') != vm.SCOPE
            or result.get('status') != 'passed' or result.get('nonce') != prepared['nonce']
            or result.get('prepare_receipt_sha256') != vm.digest(bundle / 'prepare.json')
            or result.get('artifact_sha256') != prepared['files']
            or result.get('provider_source_evidence') != prepared.get('provider_source_evidence')
            or type(result.get('qemu_returncode')) is not int or result['qemu_returncode'] != 0
            or result.get('timed_out') is not False or result.get('log_limit_exceeded') is not False
            or not 0 < console.stat().st_size <= vm.MAX_LOG_BYTES
            or result.get('console_log_bytes') != console.stat().st_size
            or result.get('console_log_sha256') != vm.digest(console)):
        raise ValueError('Require matching successful basic VM receipt and bounded console')
    for claim in ('kernel_config_modified', 'physical_tapas_tested', 'drivers_verified',
                  'harmonyos7_abi_verified', 'harmonyos7_boot_verified',
                  'selinux_enforcement_tested', 'hdf_queued_system_events_tested',
                  'hdf_pm_completion_tested', 'binder_cross_process_identity_verified'):
        if result.get(claim) is not False:
            raise ValueError('Basic VM evidence has an inconsistent proof boundary: ' + claim)
    outcome = vm.analyze_result(console.read_bytes(), prepared['nonce'], 0, False, False)
    if not outcome['native_runtime_test_passed'] or any(result.get(k) != v for k, v in outcome.items()):
        raise ValueError('Basic VM console does not independently prove its recorded pass')
    # Basic source programs are already exact bundle members. Also require the
    # currently reviewed guards, rather than a stale harness with a current label.
    for source, name in ((vm.VM_INIT, 'vm-init.c'), (vm.SELFTEST, 'access-token-selftest.c'),
                         (vm.HDF_SELFTEST, 'hdf-selftest.c')):
        if vm.digest(vm.regular(source)) != prepared['files'][name]:
            raise ValueError('Basic VM guest source differs from the current reviewed harness: ' + name)
    if prepared.get('kernel') != vm.kernel_image(bundle / 'Image'):
        raise ValueError('Basic VM kernel metadata differs from its Image')
    return {'scope': vm.SCOPE, 'nonce': prepared['nonce'],
            'prepare_receipt_sha256': vm.digest(bundle / 'prepare.json'),
            'result_receipt_sha256': vm.digest(result_path),
            'console_log_sha256': vm.digest(console), 'console_log_bytes': console.stat().st_size,
            'kernel': prepared['kernel'], 'native_stack': prepared['native_stack'],
            'files': prepared['files'], 'provider_source_evidence': prepared['provider_source_evidence'],
            'console_reparsed_pass': True,
            'external_build_authentication_performed': False}


def require_same_kernel(kernel, config, stack_receipt, basic_gate):
    actual = {'Image': vm.digest(vm.regular(kernel)), '.config': vm.digest(vm.regular(config)),
              '.hmos-native-stack.json': vm.digest(vm.regular(stack_receipt))}
    if any(actual[name] != basic_gate['files'].get(name) for name in actual):
        raise ValueError('PM and successful basic VM must use identical Image/config/stack bytes')


def initramfs(init, selftest, nonce):
    if not re.fullmatch('[0-9a-f]{32}', nonce):
        raise ValueError('Invalid PM VM nonce')
    entries = [{'name': name, 'mode': stat.S_IFDIR | mode}
               for name, mode in (('dev', 0o755), ('proc', 0o555), ('sys', 0o555), ('tmp', 0o1777))]
    entries.extend([
        {'name': 'dev/console', 'mode': stat.S_IFCHR | 0o600, 'rdevmajor': 5, 'rdevminor': 1},
        {'name': 'dev/null', 'mode': stat.S_IFCHR | 0o600, 'rdevmajor': 1, 'rdevminor': 3},
        {'name': 'hmos-vm-only', 'mode': stat.S_IFREG | 0o400, 'data': (nonce + '\n').encode()},
        {'name': 'init', 'mode': stat.S_IFREG | 0o755, 'data': vm.regular(init).read_bytes()},
        {'name': 'hdf-pm-selftest', 'mode': stat.S_IFREG | 0o755,
         'data': vm.regular(selftest).read_bytes()},
    ])
    return vm.pack_newc(entries)


def prepare(kernel, config, stack_receipt, basic_bundle, basic_run, output,
            cc='aarch64-linux-gnu-gcc', disposable=False):
    require_disposable(disposable)
    image = vm.kernel_image(kernel)
    native = verify_native(config, stack_receipt)
    basic_gate = verify_basic_gate(basic_bundle, basic_run)
    require_same_kernel(kernel, config, stack_receipt, basic_gate)
    compiler = vm.tool_path(cc)
    nonce = secrets.token_hex(16)
    if nonce == basic_gate['nonce']:
        raise ValueError('PM VM requires a fresh nonce distinct from the basic VM')
    destination = vm.new_output(output)
    selected = [(kernel, 'Image'), (config, '.config'), (stack_receipt, '.hmos-native-stack.json'),
                (VM_INIT, 'hdf-pm-init.c'), (SELFTEST, 'hdf-pm-selftest.c')]
    source_hashes = {name: vm.digest(vm.regular(source)) for source, name in selected}
    for source, name in selected:
        shutil.copyfile(vm.regular(source), destination / name)
        if vm.digest(destination / name) != source_hashes[name]:
            raise ValueError('PM VM input changed while copying: ' + name)
    flags = ['-static', '-no-pie', '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
             '-DHMOS_VM_NONCE="' + nonce + '"']
    commands = [[compiler, *flags, str(destination / source), '-o', str(destination / target)]
                for source, target in (('hdf-pm-init.c', 'init'), ('hdf-pm-selftest.c', 'hdf-pm-selftest'))]
    with (destination / 'compile.log').open('xb') as log:
        version = subprocess.run([compiler, '--version'], check=True, capture_output=True,
                                 timeout=15).stdout.decode('utf-8', 'replace')
        for command in commands:
            subprocess.run(command, check=True, stdin=subprocess.DEVNULL,
                           stdout=log, stderr=subprocess.STDOUT, timeout=120)
    if (verify_native(destination / '.config', destination / '.hmos-native-stack.json') != native
            or vm.kernel_image(destination / 'Image') != image
            or verify_basic_gate(basic_bundle, basic_run) != basic_gate
            or any(vm.digest(destination / name) != checksum for name, checksum in source_hashes.items())):
        raise ValueError('PM VM inputs or prerequisite evidence changed during preparation')
    require_same_kernel(destination / 'Image', destination / '.config',
                        destination / '.hmos-native-stack.json', basic_gate)
    executables = {name: vm.static_aarch64(destination / name) for name in ('init', 'hdf-pm-selftest')}
    (destination / 'initramfs.cpio').write_bytes(initramfs(destination / 'init',
                                                        destination / 'hdf-pm-selftest', nonce))
    receipt = {'schema': 1, 'scope': SCOPE, 'status': 'prepared-not-run', 'nonce': nonce,
               'disposable_pm_freezer_test_acknowledged': True, 'kernel': image,
               'native_stack': native, 'basic_gate': basic_gate,
               'compiler': compiler, 'compiler_version': version, 'compile_commands': commands,
               'guest_executables': executables,
               'files': {name: vm.digest(destination / name) for name in ARTIFACT_NAMES},
               'hdf_pm_freezer_cycle_test_passed': False,
               'hdf_queued_system_events_tested': False, 'hdf_consumed_receipt_ack_tested': False,
               'hdf_pm_completion_tested': False, 'kernel_config_modified': False, **UNVERIFIED}
    (destination / 'prepare.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def verify_bundle(bundle, basic_bundle, basic_run):
    bundle = Path(bundle).absolute()
    receipt = json.loads(vm.regular(bundle / 'prepare.json').read_text())
    if (receipt.get('schema') != 1 or receipt.get('scope') != SCOPE
            or receipt.get('status') != 'prepared-not-run'
            or receipt.get('disposable_pm_freezer_test_acknowledged') is not True
            or not re.fullmatch('[0-9a-f]{32}', receipt.get('nonce', ''))
            or set(receipt.get('files', {})) != set(ARTIFACT_NAMES)):
        raise ValueError('Invalid or incomplete dedicated PM VM bundle receipt')
    for claim in (*UNVERIFIED, 'hdf_pm_freezer_cycle_test_passed',
                  'hdf_queued_system_events_tested', 'hdf_consumed_receipt_ack_tested',
                  'hdf_pm_completion_tested', 'kernel_config_modified'):
        if receipt.get(claim) is not False:
            raise ValueError('Prepared PM bundle cannot claim runtime or configuration changes: ' + claim)
    for name in ARTIFACT_NAMES:
        if vm.digest(vm.regular(bundle / name)) != receipt['files'][name]:
            raise ValueError('PM VM artifact changed after preparation: ' + name)
    native = verify_native(bundle / '.config', bundle / '.hmos-native-stack.json')
    if receipt.get('native_stack') != native or receipt.get('kernel') != vm.kernel_image(bundle / 'Image'):
        raise ValueError('PM VM metadata differs from selected kernel/config/stack')
    for source, name in ((VM_INIT, 'hdf-pm-init.c'), (SELFTEST, 'hdf-pm-selftest.c')):
        if vm.digest(vm.regular(source)) != receipt['files'][name]:
            raise ValueError('PM guest source differs from current reviewed harness: ' + name)
    executables = {name: vm.static_aarch64(bundle / name) for name in ('init', 'hdf-pm-selftest')}
    if receipt.get('guest_executables') != executables:
        raise ValueError('PM executable metadata differs from actual static AArch64 files')
    if (bundle / 'initramfs.cpio').read_bytes() != initramfs(bundle / 'init', bundle / 'hdf-pm-selftest', receipt['nonce']):
        raise ValueError('PM initramfs differs from exact verified guest composition')
    basic_gate = verify_basic_gate(basic_bundle, basic_run)
    if receipt.get('basic_gate') != basic_gate or receipt['nonce'] == basic_gate['nonce']:
        raise ValueError('PM prerequisite basic VM evidence changed or nonce was reused')
    require_same_kernel(bundle / 'Image', bundle / '.config', bundle / '.hmos-native-stack.json', basic_gate)
    return receipt


def qemu_command(qemu, bundle, nonce):
    if not re.fullmatch('[0-9a-f]{32}', nonce):
        raise ValueError('Invalid PM VM nonce')
    command = vm.qemu_command(qemu, bundle)
    command[-1] += ' hmos.hdf_pm_test=' + nonce + ' suspend.pm_test_delay=0'
    return command


def analyze_result(log, nonce, returncode, timed_out=False, log_limit=False):
    if not re.fullmatch('[0-9a-f]{32}', nonce):
        raise ValueError('Invalid PM VM nonce')
    failures = []
    try:
        text = log.decode('utf-8')
    except UnicodeDecodeError:
        text = log.decode('utf-8', 'replace')
        failures.append('invalid-console-encoding')
    lines = text.replace('\r\n', '\n').splitlines()
    start = PREFIX + f'START nonce={nonce} machine=aarch64 policy=permissive-vm-only'
    child = PREFIX + f'PM_CHILD_PASS nonce={nonce} child_exit=0'
    passed = PREFIX + f'PASS nonce={nonce} child_exit=0 machine=aarch64 policy=permissive-vm-only'
    poweroff = PREFIX + f'POWEROFF nonce={nonce}'
    expected = [start, SELFTEST_PASS, child, passed, poweroff]
    if timed_out:
        failures.append('qemu-timeout')
    if log_limit:
        failures.append('qemu-log-limit')
    if returncode != 0:
        failures.append('qemu-exit-not-zero')
    for label, marker in zip(('start', 'pm-selftest-pass', 'pm-child-pass', 'pass', 'poweroff'), expected):
        if lines.count(marker) != 1:
            failures.append('missing-or-duplicate-' + label)
    if all(lines.count(marker) == 1 for marker in expected):
        positions = [lines.index(marker) for marker in expected]
        if positions != sorted(positions):
            failures.append('guest-markers-out-of-order')
    if [line for line in lines if line.startswith(PREFIX)] != [start, child, passed, poweroff]:
        failures.append('unexpected-guest-protocol-marker')
    powerdown = [index for index, line in enumerate(lines) if 'reboot: Power down' in line]
    if not powerdown or (poweroff in lines and max(powerdown) <= lines.index(poweroff)):
        failures.append('missing-kernel-powerdown-after-guest')
    bad = ('Kernel panic', 'Oops:', 'BUG:', 'Unable to handle kernel',
           PREFIX + 'FAIL', 'FAIL HDF PM:', 'Refusing:')
    if any(any(term in line for term in bad) for line in lines):
        failures.append('guest-failure-or-kernel-panic')
    if any(re.search(r'\bHdf(?:SysEventSend|Kevent\w*)\b.*\b(?:timeout|timed out|failed)\b',
                     line, flags=re.IGNORECASE) for line in lines):
        failures.append('hdf-kevent-failure-diagnostic')
    passed = not failures
    return {'hdf_pm_freezer_cycle_test_passed': passed,
            'hdf_queued_system_events_tested': passed, 'hdf_consumed_receipt_ack_tested': passed,
            'hdf_pm_completion_tested': passed, 'hdf_pm_child_exit_zero': lines.count(child) == 1,
            'failures': failures, 'qemu_returncode': returncode, 'timed_out': timed_out,
            'log_limit_exceeded': log_limit, **UNVERIFIED}


def run(bundle, basic_bundle, basic_run, output, qemu='qemu-system-aarch64', timeout=180, disposable=False):
    require_disposable(disposable)
    if type(timeout) is not int or not 90 <= timeout <= 600:
        raise ValueError('PM VM host timeout must be between 90 and 600 seconds')
    prepared = verify_bundle(bundle, basic_bundle, basic_run)
    executable = vm.tool_path(qemu)
    destination = vm.new_output(output)
    command = qemu_command(executable, bundle, prepared['nonce'])
    logfile = destination / 'console.log'
    timed_out, log_limit = False, False
    started = time.monotonic()
    with logfile.open('xb') as log:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while process.poll() is None:
                timed_out = time.monotonic() - started >= timeout
                log_limit = logfile.stat().st_size > vm.MAX_LOG_BYTES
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
    log_limit |= logfile.stat().st_size > vm.MAX_LOG_BYTES
    with logfile.open('rb') as stream:
        captured = stream.read(vm.MAX_LOG_BYTES + 1)
    outcome = analyze_result(captured, prepared['nonce'], returncode, timed_out, log_limit)
    receipt = {'schema': 1, 'scope': SCOPE,
               'status': 'passed' if outcome['hdf_pm_freezer_cycle_test_passed'] else 'failed',
               **outcome, 'qemu_command': command, 'timeout_seconds': timeout,
               'elapsed_seconds': round(time.monotonic() - started, 3),
               'nonce': prepared['nonce'], 'prepare_receipt_sha256': vm.digest(Path(bundle) / 'prepare.json'),
               'artifact_sha256': prepared['files'], 'console_log_sha256': vm.digest(logfile),
               'console_log_bytes': logfile.stat().st_size, 'basic_gate': prepared['basic_gate'],
               'kernel_config_modified': False, 'guest_policy': 'permissive-vm-only; no policy loaded'}
    (destination / 'result.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    build = actions.add_parser('prepare', help='Require actual basic VM pass and prepare a distinct PM guest')
    for name in ('kernel', 'config', 'stack-receipt', 'output'):
        build.add_argument('--' + name, type=Path, required=True)
    build.add_argument('--cc', default='aarch64-linux-gnu-gcc')
    execute = actions.add_parser('run', help='Run the admitted dedicated PM freezer guest in disposable QEMU')
    execute.add_argument('--bundle', type=Path, required=True)
    execute.add_argument('--output', type=Path, required=True)
    execute.add_argument('--qemu', default='qemu-system-aarch64')
    execute.add_argument('--timeout', type=int, default=180)
    for action in (build, execute):
        action.add_argument('--basic-bundle', type=Path, required=True)
        action.add_argument('--basic-run', type=Path, required=True)
        action.add_argument('--disposable-pm-freezer-test', action='store_true', required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == 'prepare':
            result = prepare(args.kernel, args.config, args.stack_receipt, args.basic_bundle,
                             args.basic_run, args.output, args.cc, args.disposable_pm_freezer_test)
        else:
            result = run(args.bundle, args.basic_bundle, args.basic_run, args.output,
                         args.qemu, args.timeout, args.disposable_pm_freezer_test)
        print(json.dumps(result, indent=2))
        return 0 if result['status'] in ('prepared-not-run', 'passed') else 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print('dedicated PM VM failed: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
