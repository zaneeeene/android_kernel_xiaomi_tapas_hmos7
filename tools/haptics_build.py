#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Stage the one pinned Tapas GPIO vibrator in the existing SoC module build."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / 'patches/haptics'
SOURCE = 'leds-qpnp-vibrator-ldo-tz.c'
MODULE = 'leds-qpnp-vibrator-ldo-tz.ko'
TARGET = 'hmos-haptics/leds-qpnp-vibrator-ldo-tz'
GENERATED = 'patches/hmos-haptics'
ABI_HEADERS = ('include/linux/platform_device.h', 'include/linux/of_gpio.h',
               'include/linux/gpio.h', 'include/linux/leds.h')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def materialize(destination, integration, directory=SPEC):
    """Generate build inputs from checked carried bytes, never edit the submodule."""
    directory = Path(directory)
    spec = json.loads((directory / 'source.json').read_text())
    if (spec.get('schema') != 1 or spec.get('module') != MODULE
            or spec.get('registry_target') != TARGET):
        raise ValueError('Unexpected haptics source manifest')
    source = Path(integration) / spec['carried']['path']
    patch = directory / spec['patch']['path']
    if digest(source) != spec['carried']['sha256']:
        raise ValueError('Pinned carried haptics source checksum mismatch')
    if patch.parent != directory or digest(patch) != spec['patch']['sha256']:
        raise ValueError('Pinned haptics patch checksum mismatch')
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    shutil.copy2(source, destination / SOURCE)
    result = subprocess.run(['git', 'apply', '--check', '--whitespace=error-all',
                             str(patch.resolve())], cwd=destination,
                            capture_output=True, text=True)
    if result.returncode:
        raise ValueError('Haptics patch does not apply: ' + result.stderr[-2000:])
    subprocess.run(['git', 'apply', '--whitespace=error-all', str(patch.resolve())],
                   cwd=destination, check=True, capture_output=True, text=True)
    if digest(destination / SOURCE) != spec['output_sha256']:
        raise ValueError('Patched haptics source checksum mismatch')
    shutil.copy2(directory / 'source.json', destination / 'source.json')
    shutil.copy2(patch, destination / patch.name)
    return spec


def registry():
    # No private vendor APIs or includes: this driver uses the kernel's real
    # LED and GPIO interfaces. Required kernel options are checked, not forged
    # in autoconf_vendor.h. The output has the exact stock basename.
    return ('# Generated scoped Tapas haptics registry; do not edit.\n'
            'def register_modules(registry):\n'
            '    registry.register(\n'
            f'        name = "{TARGET}",\n'
            f'        out = "{MODULE}",\n'
            f'        srcs = ["hmos-haptics/{SOURCE}"],\n'
            '        copts = ["-Werror", "-Wmissing-prototypes", "-Wmissing-declarations"],\n'
            '    )\n')


def prepare(source_root, kernel, soc, kernel_output, receipt):
    """Run after Gate 4 resets the SoC tree and before exact stock selection."""
    source_root, kernel, soc, kernel_output = map(Path,
                                                (source_root, kernel, soc, kernel_output))
    spec = json.loads((source_root / 'source.json').read_text())
    if (spec.get('schema') != 1 or spec.get('module') != MODULE
            or spec.get('registry_target') != TARGET
            or digest(source_root / SOURCE) != spec['output_sha256']
            or digest(source_root / spec['patch']['path']) != spec['patch']['sha256']):
        raise ValueError('Generated haptics input checksum/identity mismatch')
    head = subprocess.run(['git', '-C', str(kernel), 'rev-parse', 'HEAD'], check=True,
                          text=True, capture_output=True).stdout.strip()
    if head != spec['ack_commit']:
        raise ValueError('Haptics requires the pinned ACK commit')
    references = {item['path']: item for item in spec['ack_reference']}
    for path in ABI_HEADERS:
        if digest(kernel / path) != references[path]['sha256']:
            raise ValueError('Haptics ACK interface header drift: ' + path)
    config_path = kernel_output / '.config'
    config = dict(line.split('=', 1) for line in config_path.read_text().splitlines()
                  if line.startswith('CONFIG_') and '=' in line)
    for name, values in spec['required_config'].items():
        if config.get('CONFIG_' + name) not in values:
            raise ValueError('Haptics requires actual kernel CONFIG_' + name
                             + '=' + '/'.join(values))
    symvers = kernel_output / 'Module.symvers'
    if not symvers.is_file() or not symvers.stat().st_size:
        raise ValueError('Haptics requires the compiled GKI Module.symvers')
    target = soc / 'hmos-haptics'
    if target.is_symlink():
        raise ValueError('Refusing a symlink haptics build directory')
    marker = target / 'source-receipt.json'
    if target.exists():
        if marker.is_symlink() or not marker.is_file():
            raise ValueError('Refusing an unrecognized haptics build directory')
        old = json.loads(marker.read_text())
        if old.get('schema') != 1 or old.get('module') != MODULE:
            raise ValueError('Unrecognized haptics generation receipt')
        for name in (SOURCE, 'modules.bzl'):
            if (target / name).is_symlink() or digest(target / name) != old['generated_files'][name]:
                raise ValueError('Generated haptics build input drift: ' + name)
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_root / SOURCE, target / SOURCE)
    (target / 'modules.bzl').write_text(registry())
    # Never accept an old .ko as this invocation's compiler output. Its object
    # remains a normal Kbuild dependency, with updated source timestamps.
    output = soc / MODULE
    if output.is_symlink():
        raise ValueError('Refusing a symlink haptics module output')
    output.unlink(missing_ok=True)
    result = {
        'schema': 1, 'status': 'prepared-not-compiled', 'module': MODULE,
        'registry_target': TARGET, 'source_manifest_sha256': digest(source_root / 'source.json'),
        'source': spec, 'kernel_config_sha256': digest(config_path),
        'kernel_symvers_sha256': digest(symvers),
        'generated_files': {name: digest(target / name) for name in (SOURCE, 'modules.bzl')},
        'compile_route': 'stock selector -> k618_soc_kbuild.py -> actual GKI Kbuild/modpost',
        'module_compiled': False, 'harmonyos7_runtime_verified': False,
    }
    write_json(marker, result)
    write_json(receipt, result)
    return result


def modinfo(path):
    """Read the real ELF64 section table and .modinfo; do not execute the module."""
    data = Path(path).read_bytes()
    if (len(data) < 64 or data[:7] != b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<HH', data, 16) != (1, 183)):
        raise ValueError('Haptics output must be an ELF64 little-endian AArch64 module')
    offset = struct.unpack_from('<Q', data, 40)[0]
    size, count, strings = struct.unpack_from('<HHH', data, 58)
    if (size != 64 or not count or strings >= count
            or offset + size * count > len(data)):
        raise ValueError('Invalid haptics ELF section table')
    sections = [struct.unpack_from('<IIQQQQIIQQ', data, offset + size * i)
                for i in range(count)]
    shstr = sections[strings]
    if (shstr[1] != 3 or not shstr[5] or shstr[4] < 64
            or shstr[4] + shstr[5] > len(data)):
        raise ValueError('Invalid haptics ELF section-name table bounds')
    names = data[shstr[4]:shstr[4] + shstr[5]]
    if not names.endswith(b'\0'):
        raise ValueError('Unterminated haptics ELF section-name table')
    entries = []
    for section in sections:
        if section[0] >= len(names):
            raise ValueError('Invalid haptics ELF section name')
        if names[section[0]:].split(b'\0', 1)[0] == b'.modinfo':
            if section[4] + section[5] > len(data):
                raise ValueError('Invalid haptics .modinfo bounds')
            entries.append(data[section[4]:section[4] + section[5]])
    if len(entries) != 1:
        raise ValueError('Expected one real haptics .modinfo section')
    result = {}
    for field in entries[0].split(b'\0'):
        if b'=' in field:
            name, value = field.decode('utf-8').split('=', 1)
            result.setdefault(name, []).append(value)
    return result


def verify_output(soc, kernel_output, receipt, build_exit):
    result = {'schema': 1, 'module': MODULE, 'vendor_build_exit_code': build_exit,
              'module_compiled': False, 'harmonyos7_runtime_verified': False}
    try:
        if build_exit != 0:
            raise ValueError('The vendor Kbuild/modpost invocation failed: ' + str(build_exit))
        module = Path(soc) / MODULE
        source = json.loads((Path(soc) / 'hmos-haptics/source-receipt.json').read_text())
        for name in (SOURCE, 'modules.bzl'):
            if digest(Path(soc) / 'hmos-haptics' / name) != source['generated_files'][name]:
                raise ValueError('Haptics input changed during the build: ' + name)
        if (digest(Path(kernel_output) / '.config') != source['kernel_config_sha256']
                or digest(Path(kernel_output) / 'Module.symvers') != source['kernel_symvers_sha256']):
            raise ValueError('GKI configuration/symbols changed during the haptics build')
        info = modinfo(module)
        release = (Path(kernel_output) / 'include/config/kernel.release').read_text().strip()
        version = info.get('vermagic', [])
        if (not release or len(version) != 1 or not version[0].split()
                or version[0].split()[0] != release):
            raise ValueError('Haptics vermagic does not match the compiled GKI release')
        if not any('Cqcom,qpnp-vibrator-ldo-tz' in value for value in info.get('alias', [])):
            raise ValueError('Haptics output has no expected OF compatible alias')
        if info.get('name') != ['leds_qpnp_vibrator_ldo_tz'] or len(info.get('depends', [])) != 1:
            raise ValueError('Haptics output lacks exact module identity/dependency metadata')
        result.update(status='module-built-runtime-unverified', module_compiled=True,
                      module_sha256=digest(module), kernel_release=release, modinfo=info,
                      source_manifest_sha256=source['source_manifest_sha256'])
    except (OSError, ValueError, KeyError, struct.error) as error:
        result.update(status='module-verification-failed', error=str(error))
        write_json(receipt, result)
        raise ValueError(str(error)) from error
    write_json(receipt, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    stage = sub.add_parser('prepare')
    stage.add_argument('--source-root', required=True)
    stage.add_argument('--kernel', required=True)
    for command in (stage, sub.add_parser('verify-output')):
        command.add_argument('--soc', required=True)
        command.add_argument('--kernel-output', required=True)
        command.add_argument('--receipt', required=True)
        if command is not stage:
            command.add_argument('--build-exit', type=int, required=True)
    args = vars(parser.parse_args())
    action = args.pop('action')
    try:
        result = prepare(**args) if action == 'prepare' else verify_output(**args)
        print(json.dumps({name: result[name] for name in
                          ('status', 'module', 'module_compiled')}, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print('ERROR: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
