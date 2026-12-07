#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Apply a pinned NEXT interface stack without editing the upstream integration."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SUB = ROOT / 'kernel/sm6225'
STACK = ROOT / 'patches/linux-6.18'
CLANG_LIB = 'k618/ws/prebuilts/clang/host/linux-x86/clang-r584948c/lib'
VENDOR_FRAGMENT = 'k618_hmos7_vendor_expansion.bzl'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git(root, *args, check=True):
    return subprocess.run(['git', '-C', str(root), *map(str, args)], check=check,
                          text=True, capture_output=True)


def load_pdr_port():
    spec = importlib.util.spec_from_file_location('overlay_pdr_port', ROOT / 'tools/pdr_build.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    record, identity = module.load_manifest()
    return module, record, identity


def common_provider_requirement():
    _, _, identity = load_pdr_port()
    return {'manifest': 'patches/pdr/manifest.json', 'sha256': identity}


def load_stack(directory, expected_base=None):
    directory = Path(directory).resolve()
    manifest_path = directory / 'series.json'
    record = json.loads(manifest_path.read_text())
    if record.get('schema') != 1 or not re.fullmatch('[0-9a-f]{40}', record.get('base_ack_commit', '')):
        raise ValueError('Invalid stack schema or ACK base')
    if expected_base is not None and record['base_ack_commit'] != expected_base:
        raise ValueError('Stack targets a different ACK base')
    if not record.get('compatibility_scope') or not record.get('patches'):
        raise ValueError('A stack must declare its actual scope and include patches')
    names = set()
    for item in record['patches']:
        name = item['path']
        path = directory / name
        if (Path(name).is_absolute() or path.is_symlink()
                or not path.resolve().is_relative_to(directory) or name in names):
            raise ValueError('Unsafe/duplicate patch path')
        names.add(name)
        if not re.fullmatch('[0-9a-f]{64}', item.get('sha256', '')) or digest(path) != item['sha256']:
            raise ValueError('Patch checksum mismatch: ' + name)
    config = record.get('config', [])
    if not config or len(config) != len(set(config)) or any(not re.fullmatch('[A-Z][A-Z0-9_]*', name) for name in config):
        raise ValueError('Invalid or missing kernel configuration symbols')
    disabled = record.get('config_disable', [])
    if (len(disabled) != len(set(disabled)) or set(disabled) & set(config)
            or any(not re.fullmatch('[A-Z][A-Z0-9_]*', name) for name in disabled)):
        raise ValueError('Invalid disabled kernel configuration symbols')
    if ('required_common_provider' in record
            and record['required_common_provider'] != common_provider_requirement()):
        raise ValueError('Native stack requires a different common provider manifest')
    return record, digest(manifest_path)


def apply_stack(kernel, directory):
    kernel = Path(kernel).resolve()
    directory = Path(directory).resolve()
    record, identity = load_stack(directory)
    if git(kernel, 'rev-parse', 'HEAD').stdout.strip() != record['base_ack_commit']:
        raise ValueError('Kernel checkout differs from the stack ACK base')
    applied = []
    for item in record['patches']:
        path = directory / item['path']
        probe = git(kernel, 'apply', '--check', '--whitespace=error-all', '--', path, check=False)
        if probe.returncode == 0:
            git(kernel, 'apply', '--whitespace=error-all', '--', path)
            outcome = 'applied'
        elif git(kernel, 'apply', '--reverse', '--check', '--', path, check=False).returncode == 0:
            outcome = 'already-applied'
        else:
            raise ValueError('Patch does not apply to the actual generated tree: '
                             + item['path'] + '\n' + probe.stderr[-3000:])
        applied.append({'path': item['path'], 'sha256': item['sha256'], 'outcome': outcome})
    receipt = {'schema': 1, 'stack_sha256': identity, 'base_ack_commit': record['base_ack_commit'],
               'patches': applied, 'compatibility_scope': record['compatibility_scope'],
               'harmonyos7_abi_verified': False, 'harmonyos7_boot_verified': False}
    if 'required_common_provider' in record:
        receipt['required_common_provider'] = record['required_common_provider']
        # Sparse native application does not establish either provider's bytes.
        receipt['common_provider_source_verified'] = False
    (kernel / '.hmos-native-stack.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def verify_config(config, directory):
    record, identity = load_stack(directory)
    lines = set(Path(config).read_text().splitlines())
    for name in record['config']:
        if 'CONFIG_' + name + '=y' not in lines:
            raise ValueError('Kconfig did not retain required native ABI option: ' + name)
    for name in record.get('config_disable', []):
        if 'CONFIG_' + name + '=y' in lines or 'CONFIG_' + name + '=m' in lines:
            raise ValueError('Conflicting implementation enabled: ' + name)
    return {'scope': 'native-interface-config-only', 'stack_sha256': identity,
            'enabled': record['config'], 'disabled': record.get('config_disable', []),
            'harmonyos7_abi_verified': False}


def prepare_overlay(build_root, directory=STACK, integration=SUB, native_abi=True):
    """Apply reviewed build fixes and optional native hooks after resets."""
    directory = Path(directory).resolve()
    integration = Path(integration).resolve()
    root = Path(build_root).resolve()
    lock = json.loads((ROOT / 'sources.lock.json').read_text())
    record, identity = (load_stack(directory, lock['kernel_integration']['ack_commit'])
                        if native_abi else (None, None))
    hook_source = digest(Path(__file__))
    spec = importlib.util.spec_from_file_location('haptics_build', ROOT / 'tools/haptics_build.py')
    haptics = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(haptics)
    haptics_inputs = json.loads((haptics.SPEC / 'source.json').read_text())
    haptics_identity = hashlib.sha256(''.join((
        digest(ROOT / 'tools/haptics_build.py'), digest(haptics.SPEC / 'source.json'),
        digest(haptics.SPEC / haptics_inputs['patch']['path']),
        digest(integration / haptics_inputs['carried']['path']))).encode()).hexdigest()
    audio_identity = digest(ROOT / 'tools/audio_build.py')
    audio_abi_identity = digest(ROOT / 'tools/module_abi.py')
    audio_spec = importlib.util.spec_from_file_location('audio_port', ROOT / 'tools/audio_build.py')
    audio = importlib.util.module_from_spec(audio_spec)
    audio_spec.loader.exec_module(audio)
    audio_port, audio_port_identity = audio.load_port_series()
    pdr, pdr_port, pdr_identity = load_pdr_port()
    pdr_tool_identity = digest(ROOT / 'tools/pdr_build.py')
    pdr_inputs = pdr_tool_identity + pdr_identity + ''.join(
        digest(pdr.SPEC / item['patch']['path']) for item in pdr_port['providers'].values())
    key = hashlib.sha256((lock['kernel_integration']['commit'] + (identity or 'baseline')
                          + hook_source + haptics_identity + audio_identity + audio_abi_identity + audio_port_identity
                          + pdr_inputs).encode()).hexdigest()[:20]
    destination = root / (('hmos-native-' if native_abi else 'hmos-baseline-')
                          + 'integration-' + key)
    marker = destination / '.hmos-overlay.json'
    if destination.exists():
        if not marker.is_file() or json.loads(marker.read_text()).get('key') != key:
            raise ValueError('Refusing to overwrite an unrecognized integration overlay')
        receipt = json.loads(marker.read_text())
        for name, expected in receipt['generated_scripts'].items():
            if digest(destination / name) != expected:
                raise ValueError('Generated integration script was modified: ' + name)
        return destination, identity
    root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix='.hmos-overlay-', dir=root))
    try:
        for name in ('scripts', 'kernel-6.18', 'patches', 'profiles', 'provenance', 'tools'):
            shutil.copytree(integration / name, temporary / name, symlinks=False)
        haptics.materialize(temporary / haptics.GENERATED, integration)
        haptics_tool = temporary / 'kernel-6.18/hmos_haptics_build.py'
        shutil.copy2(ROOT / 'tools/haptics_build.py', haptics_tool)
        audio_tool = temporary / 'kernel-6.18/hmos_audio_build.py'
        shutil.copy2(ROOT / 'tools/audio_build.py', audio_tool)
        audio_abi_tool = temporary / 'kernel-6.18/hmos_module_abi.py'
        shutil.copy2(ROOT / 'tools/module_abi.py', audio_abi_tool)
        audio_directory = temporary / 'patches/audio'
        if audio_directory.exists():
            raise ValueError('Unexpected upstream audio port directory')
        audio_directory.mkdir()
        for name in ['active-series.json'] + [item['path'] for item in audio_port['patches']]:
            shutil.copy2(audio.PORT_SPEC / name, audio_directory / name)
        pdr_tool = temporary / 'kernel-6.18/hmos_pdr_build.py'
        shutil.copy2(ROOT / 'tools/pdr_build.py', pdr_tool)
        pdr_directory = temporary / 'patches/pdr'
        if pdr_directory.exists():
            raise ValueError('Unexpected upstream PDR port directory')
        pdr_directory.mkdir()
        for name in [pdr.MANIFEST] + [v['patch']['path'] for v in pdr_port['providers'].values()]:
            shutil.copy2(pdr.SPEC / name, pdr_directory / name)
        audio_script = temporary / 'scripts/tapas-audio.sh'
        audio_script.write_text(
            '#!/usr/bin/env bash\nset -euo pipefail\n'
            '[ "${K618_LIMITS_VERIFIED:-}" = 1 ] || '
            '{ echo "Use the resource-limited audio action" >&2; exit 2; }\n'
            '. "$(dirname -- "${BASH_SOURCE[0]}")/project-env.sh"\n'
            '# Stage only: use the already compiled vendor/kernel inputs.\n'
            'exec python3 "$PROJECT_ROOT/kernel-6.18/hmos_audio_build.py" run '
            '--build-root "$BUILD_ROOT" --integration ' + shlex.quote(str(integration))
            + ' --jobs "${JOBS:-4}"\n')
        script = temporary / 'kernel-6.18/k618_gki.sh'
        text = script.read_text()
        pdr_anchor = '$M gki_defconfig > $O/../gki-config.log 2>&1'
        if text.count(pdr_anchor) != 1:
            raise ValueError('Pinned common GKI provider hook point changed')
        pdr_gki = ('python3 "$K618_DIR/hmos_pdr_build.py" prepare --provider ack '
                   '--source-root "$W/common" --manifest-root "$K618_DIR/../patches/pdr" || exit 1')
        text = text.replace(pdr_anchor, pdr_gki + '\n' + pdr_anchor)
        if native_abi:
            target = '$M gki_defconfig > $O/../gki-config.log 2>&1'
            if text.count(target) != 1:
                raise ValueError('Pinned upstream GKI hook point changed')
            before = ('python3 ' + shlex.quote(str(Path(__file__).resolve()))
                      + ' apply --kernel "$W/common" --stack ' + shlex.quote(str(directory)) + ' || exit 1')
            after = ('"$W/common/scripts/config" --file "$O/.config" '
                     + ' '.join('--enable ' + x for x in record['config'])
                     + ' ' + ' '.join('--disable ' + x for x in record.get('config_disable', []))
                     + ' || exit 1')
            text = text.replace(target, before + '\n' + target + '\n' + after)
            oldconfig = '$M olddefconfig >> $O/../gki-config.log 2>&1'
            if text.count(oldconfig) != 1:
                raise ValueError('Pinned upstream olddefconfig hook point changed')
            verify = ('python3 ' + shlex.quote(str(Path(__file__).resolve()))
                      + ' verify-config --config "$O/.config" --stack '
                      + shlex.quote(str(directory)) + ' || exit 1')
            text = text.replace(oldconfig, oldconfig + '\n' + verify)
            if 'DRIVERS_HDF' in record['config']:
                build = '$M -j$J Image modules >'
                if text.count(build) != 1:
                    raise ValueError('Pinned upstream Image build hook changed')
                # Report independent HDF compile errors together, but preserve
                # make's failure and never start Image after a failed target.
                precompile = ('$M -k -j$J drivers/hdf/ > "$O/../gki-hdf-precompile.log" 2>&1 '
                              '|| { tail -150 "$O/../gki-hdf-precompile.log"; '
                              'echo "HDF precompile failed; full kernel build not started"; exit 1; }')
                text = text.replace(build, precompile + '\n' + build)
        script.write_text(text)
        soc_script = temporary / 'kernel-6.18/k618_soc_build.sh'
        text = soc_script.read_text()
        copies = 'python3 -I $K618_DIR/k618_soc_kbuild.py copies $S $W/common || exit 1'
        if text.count(copies) != 1:
            raise ValueError('Pinned common SoC provider hook point changed')
        pdr_soc = ('python3 "$K618_DIR/hmos_pdr_build.py" prepare --provider soc '
                   '--source-root "$S" --manifest-root "$K618_DIR/../patches/pdr" || exit 1')
        soc_script.write_text(text.replace(copies, copies + '\n' + pdr_soc))
        wrapper = temporary / 'scripts/run-limited.sh'
        text = wrapper.read_text()
        actions = 'vendor-modules|tapas-media|'
        if text.count(actions) != 2:
            raise ValueError('Pinned resource-wrapper action allowlist changed')
        text = text.replace(actions, 'vendor-modules|tapas-media|tapas-audio|')
        boundary = 'env BUILD_ROOT="$BUILD_ROOT" '
        if text.count(boundary) != 3:
            raise ValueError('Pinned upstream resource-wrapper environment branches changed')
        environment = '. "$here/project-env.sh"\n'
        if text.count(environment) != 1:
            raise ValueError('Pinned upstream project environment hook changed')
        text = text.replace(environment, environment
                            + '[ -r "$BUILD_ROOT/' + CLANG_LIB + '/libclang.so" ] || '
                            + '{ echo "Missing pinned bindgen libclang" >&2; exit 2; }\n')
        # sudo discards outer variables. Set this on the inner env invocation in
        # all three execution branches, without adding a host-library fallback.
        text = text.replace(boundary, boundary + 'LIBCLANG_PATH="$BUILD_ROOT/' + CLANG_LIB + '" ')
        wrapper.write_text(text)
        vendor = temporary / 'scripts/vendor-modules.sh'
        text = vendor.read_text()
        before_select = 'soc="$K618/soc"\ntargets='
        after_build = 'build_rc=$?\nset -e\n'
        before_build = '\nset +e\nconfigs=configs/canoe_perf.bzl,'
        after_power = '[ "$SM6225_POWER" != 1 ] || configs=$configs,k618_sm6225_power.bzl\n'
        if (text.count(before_select) != 1 or text.count(after_build) != 1
                or text.count(before_build) != 1 or text.count(after_power) != 1):
            raise ValueError('Pinned upstream vendor-expansion hook points changed')
        text = text.replace(before_select,
                            'soc="$K618/soc"\n'
                            'rm -f -- "$BUILD_ROOT/haptics-source-receipt.json" "$BUILD_ROOT/haptics-build-result.json"\n'
                            'python3 "$PROJECT_ROOT/kernel-6.18/hmos_haptics_build.py" prepare \\\n'
                            '  --source-root "$PROJECT_ROOT/patches/hmos-haptics" \\\n'
                            '  --kernel "$K618/ws/common" --soc "$soc" \\\n'
                            '  --kernel-output "$K618/out-gki" \\\n'
                            '  --receipt "$BUILD_ROOT/haptics-source-receipt.json"\n'
                            'targets=')
        text = text.replace(after_build,
                            'build_rc=$?\n'
                            'python3 "$PROJECT_ROOT/kernel-6.18/hmos_haptics_build.py" verify-output \\\n'
                            '  --soc "$soc" --kernel-output "$K618/out-gki" \\\n'
                            '  --build-exit "$build_rc" \\\n'
                            '  --receipt "$BUILD_ROOT/haptics-build-result.json"\n'
                            'haptics_rc=$?\n'
                            'if [ "$build_rc" -eq 0 ] && [ "$haptics_rc" -ne 0 ]; then build_rc=$haptics_rc; fi\n'
                            'set -e\n')
        # Gate 4 resets soc/configs. Copy only after it has finished, while
        # errexit is still enabled; append last so the initial gate stays n.
        text = text.replace(before_build,
                            '\ncase " $targets " in\n'
                            '  *" hmos-haptics/leds-qpnp-vibrator-ldo-tz "*) ;;\n'
                            '  *) echo "Missing exact Tapas haptics stock target" >&2; exit 2 ;;\n'
                            'esac\n'
                            '# The expanded scope selects the real charger implementation.\n'
                            'cp "$PROJECT_ROOT/kernel-6.18/' + VENDOR_FRAGMENT + '" "$soc/configs/"\n'
                            + before_build)
        text = text.replace(after_power, after_power
                            + 'configs=$configs,' + VENDOR_FRAGMENT + '\n')
        vendor.write_text(text)
        fragment = temporary / 'kernel-6.18' / VENDOR_FRAGMENT
        fragment.write_text('# Public vendor compile scope only; runtime remains unverified.\n'
                            'k618_hmos7_vendor_expansion_config = {\n'
                            '    "CONFIG_QTI_BATTERY_CHARGER": "m",\n'
                            '}\n')
        marker_data = {'schema': 1, 'key': key, 'stack_sha256': identity,
                       'haptics_inputs_sha256': haptics_identity,
                       'audio_tool_sha256': audio_identity,
                       'audio_abi_tool_sha256': audio_abi_identity,
                       'audio_port_sha256': audio_port_identity,
                       'pdr_tool_sha256': pdr_tool_identity,
                       'pdr_manifest_sha256': pdr_identity,
                       'pdr_inputs_sha256': hashlib.sha256(pdr_inputs.encode()).hexdigest(),
                       'integration_commit': lock['kernel_integration']['commit'],
                       'libclang_path_relative_to_build_root': CLANG_LIB,
                       'generated_scripts': {
                           'kernel-6.18/k618_gki.sh': digest(script),
                           'scripts/run-limited.sh': digest(wrapper),
                           'scripts/vendor-modules.sh': digest(vendor),
                           'kernel-6.18/' + VENDOR_FRAGMENT: digest(fragment)}}
        marker_data['generated_scripts']['kernel-6.18/hmos_haptics_build.py'] = digest(haptics_tool)
        marker_data['generated_scripts']['kernel-6.18/hmos_audio_build.py'] = digest(audio_tool)
        marker_data['generated_scripts']['kernel-6.18/hmos_module_abi.py'] = digest(audio_abi_tool)
        marker_data['generated_scripts']['kernel-6.18/hmos_pdr_build.py'] = digest(pdr_tool)
        marker_data['generated_scripts']['kernel-6.18/k618_soc_build.sh'] = digest(soc_script)
        for path in sorted(pdr_directory.iterdir()):
            marker_data['generated_scripts'][str(path.relative_to(temporary))] = digest(path)
        marker_data['generated_scripts']['scripts/tapas-audio.sh'] = digest(audio_script)
        for path in sorted(audio_directory.iterdir()):
            marker_data['generated_scripts'][str(path.relative_to(temporary))] = digest(path)
        for path in sorted((temporary / haptics.GENERATED).iterdir()):
            marker_data['generated_scripts'][str(path.relative_to(temporary))] = digest(path)
        (temporary / '.hmos-overlay.json').write_text(json.dumps(marker_data, indent=2) + '\n')
        temporary.rename(destination)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return destination, identity


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    a = sub.add_parser('apply')
    a.add_argument('--kernel', required=True)
    a.add_argument('--stack', required=True)
    v = sub.add_parser('verify-config')
    v.add_argument('--config', required=True)
    v.add_argument('--stack', required=True)
    args = p.parse_args()
    try:
        result = (apply_stack(args.kernel, args.stack) if args.action == 'apply'
                  else verify_config(args.config, args.stack))
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
        print('ERROR: ' + str(e), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
