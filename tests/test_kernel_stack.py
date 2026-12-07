# SPDX-License-Identifier: MIT
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('kernel_stack', Path(__file__).resolve().parents[1] / 'tools/kernel_stack.py')
k = importlib.util.module_from_spec(spec)
spec.loader.exec_module(k)


class KernelStackTests(unittest.TestCase):
    def fixture(self, root):
        tree = root / 'kernel'; tree.mkdir()
        def git(*args):
            return subprocess.run(['git', '-C', str(tree), *args], check=True, text=True, capture_output=True).stdout.strip()
        git('init', '-q')
        git('config', 'user.name', 'Patch fixture')
        git('config', 'user.email', 'fixture@invalid')
        (tree / 'file').write_text('original\n')
        git('add', 'file'); git('commit', '-qm', 'fixture base')
        base = git('rev-parse', 'HEAD')
        (tree / 'file').write_text('native-interface\n')
        patch = git('diff') + '\n'
        git('checkout', '--', 'file')
        stack = root / 'stack'; stack.mkdir()
        patch_path = stack / '0001-fixture.patch'; patch_path.write_text(patch)
        record = {'schema': 1, 'base_ack_commit': base, 'compatibility_scope': 'test fixture only',
                  'patches': [{'path': patch_path.name, 'sha256': hashlib.sha256(patch_path.read_bytes()).hexdigest()}],
                  'config': ['ACCESS_TOKENID', 'BINDER_SENDER_INFO']}
        (stack / 'series.json').write_text(json.dumps(record))
        return tree, stack, record

    def test_apply_and_idempotence_and_honest_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, stack, _ = self.fixture(Path(tmp))
            result = k.apply_stack(tree, stack)
            self.assertEqual((tree / 'file').read_text(), 'native-interface\n')
            self.assertEqual(result['patches'][0]['outcome'], 'applied')
            self.assertFalse(result['harmonyos7_abi_verified'])
            self.assertFalse(result['harmonyos7_boot_verified'])
            self.assertEqual(k.apply_stack(tree, stack)['patches'][0]['outcome'], 'already-applied')

    def test_wrong_patch_bytes_rejected_before_application(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, stack, record = self.fixture(Path(tmp))
            (stack / record['patches'][0]['path']).write_text('tampered')
            with self.assertRaises(ValueError): k.apply_stack(tree, stack)
            self.assertEqual((tree / 'file').read_text(), 'original\n')

    def test_wrong_base_and_path_escape_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, stack, record = self.fixture(Path(tmp))
            with self.assertRaises(ValueError): k.load_stack(stack, '0' * 40)
            record['patches'][0]['path'] = '../escaped.patch'
            (stack / 'series.json').write_text(json.dumps(record))
            with self.assertRaises(ValueError): k.apply_stack(tree, stack)

    def test_incompatible_tree_refuses_to_fake_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree, stack, _ = self.fixture(Path(tmp))
            (tree / 'file').write_text('different content\n')
            with self.assertRaises(ValueError): k.apply_stack(tree, stack)
            self.assertFalse((tree / '.hmos-native-stack.json').exists())

    def test_kconfig_dependency_drop_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); _, stack, record = self.fixture(root)
            record['config_disable'] = ['ANDROID_BINDER_IPC_RUST']
            (stack / 'series.json').write_text(json.dumps(record))
            config = root / '.config'; config.write_text('CONFIG_ACCESS_TOKENID=y\n')
            with self.assertRaises(ValueError): k.verify_config(config, stack)
            config.write_text('CONFIG_ACCESS_TOKENID=y\nCONFIG_BINDER_SENDER_INFO=y\n')
            self.assertFalse(k.verify_config(config, stack)['harmonyos7_abi_verified'])
            config.write_text(config.read_text() + 'CONFIG_ANDROID_BINDER_IPC_RUST=y\n')
            with self.assertRaises(ValueError): k.verify_config(config, stack)

    def test_overlay_preserves_upstream_and_checks_final_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); _, stack, record = self.fixture(root)
            lock = json.loads((k.ROOT / 'sources.lock.json').read_text())
            record['base_ack_commit'] = lock['kernel_integration']['ack_commit']
            (stack / 'series.json').write_text(json.dumps(record))
            original = k.digest(k.SUB / 'kernel-6.18/k618_gki.sh')
            destination, identity = k.prepare_overlay(root, stack)
            content = (destination / 'kernel-6.18/k618_gki.sh').read_text()
            self.assertIn('apply --kernel', content)
            self.assertIn('verify-config --config', content)
            self.assertIn('|| exit 1', content)
            self.assertLess(content.index('apply --kernel'), content.index('$M gki_defconfig'))
            self.assertGreater(content.index('verify-config --config'), content.index('$M olddefconfig'))
            self.assertEqual(original, k.digest(k.SUB / 'kernel-6.18/k618_gki.sh'))
            self.assertEqual(k.prepare_overlay(root, stack), (destination, identity))

    def test_shell_content_not_allowed_in_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, stack, record = self.fixture(Path(tmp))
            record['config'] = ['TOKEN;touch /tmp/x']
            (stack / 'series.json').write_text(json.dumps(record))
            with self.assertRaises(ValueError): k.load_stack(stack)

    def test_hdf_precompile_uses_real_kbuild_target_and_fails_before_full_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, stack, record = self.fixture(root)
            lock = json.loads((k.ROOT / 'sources.lock.json').read_text())
            record['base_ack_commit'] = lock['kernel_integration']['ack_commit']
            record['config'].append('DRIVERS_HDF')
            (stack / 'series.json').write_text(json.dumps(record))
            destination, _ = k.prepare_overlay(root, stack)
            script = destination / 'kernel-6.18/k618_gki.sh'
            text = script.read_text()
            line, = [line for line in text.splitlines() if line.startswith('$M -k -j$J drivers/hdf/')]
            self.assertLess(text.index('verify-config --config'), text.index(line))
            self.assertLess(text.index(line), text.index('$M -j$J Image modules >'))
            subprocess.run(['bash', '-n', str(script)], check=True)
            fake = root / 'fixture-make'
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit "${FIXTURE_HDF_RC:-0}"\n')
            fake.chmod(0o700)
            out = root / 'out'; out.mkdir()
            for status in ('0', '9'):
                env = dict(os.environ, M=str(fake), J='3', O=str(out), FIXTURE_HDF_RC=status)
                result = subprocess.run(['bash', '-c', line + '\nprintf "FULL_BUILD_NEXT\\n"\n'],
                                        text=True, capture_output=True, env=env)
                self.assertEqual((root / 'gki-hdf-precompile.log').read_text(), '-k\n-j3\ndrivers/hdf/\n')
                self.assertEqual(result.returncode, 0 if status == '0' else 1)
                self.assertEqual('FULL_BUILD_NEXT' in result.stdout, status == '0')
            if shutil.which('make'):
                attempted = root / 'independent-unit-attempted'
                makefile = root / 'diagnostic.mk'
                makefile.write_text('.PHONY: drivers/hdf/ bad good\n'
                                    'drivers/hdf/: bad good\n'
                                    'bad:\n\t@false\n'
                                    'good:\n\t@touch ' + shlex.quote(str(attempted)) + '\n')
                fake.write_text('#!/bin/sh\nexec make -f ' + shlex.quote(str(makefile)) + ' "$@"\n')
                env = dict(os.environ, M=str(fake), J='1', O=str(out))
                result = subprocess.run(['bash', '-c', line + '\nprintf "FULL_BUILD_NEXT\\n"\n'],
                                        text=True, capture_output=True, env=env)
                self.assertTrue(attempted.is_file(), 'Independent unit must be attempted after the first failure')
                self.assertEqual(result.returncode, 1)
                self.assertNotIn('FULL_BUILD_NEXT', result.stdout)
            baseline, _ = k.prepare_overlay(root, native_abi=False)
            self.assertNotIn('gki-hdf-precompile.log',
                             (baseline / 'kernel-6.18/k618_gki.sh').read_text())

    def test_baseline_overlay_pins_bindgen_after_all_resource_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            source_wrapper = k.digest(k.SUB / 'scripts/run-limited.sh')
            source_gki = k.digest(k.SUB / 'kernel-6.18/k618_gki.sh')
            destination, identity = k.prepare_overlay(tmp, native_abi=False)
            self.assertIsNone(identity)
            wrapper = (destination / 'scripts/run-limited.sh').read_text()
            self.assertEqual(wrapper.count('env BUILD_ROOT="$BUILD_ROOT" LIBCLANG_PATH="$BUILD_ROOT/'
                                           + k.CLANG_LIB + '" '), 3)
            subprocess.run(['bash', '-n', str(destination / 'scripts/run-limited.sh')], check=True)
            self.assertIn('hmos_pdr_build.py', (destination / 'kernel-6.18/k618_gki.sh').read_text())
            self.assertEqual(k.digest(k.SUB / 'kernel-6.18/k618_gki.sh'), source_gki)
            self.assertEqual(k.digest(k.SUB / 'scripts/run-limited.sh'), source_wrapper)
            self.assertEqual(k.prepare_overlay(tmp, native_abi=False), (destination, None))
            receipt = json.loads((destination / '.hmos-overlay.json').read_text())
            self.assertEqual(receipt['libclang_path_relative_to_build_root'], k.CLANG_LIB)

    def test_modified_generated_resource_wrapper_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination, _ = k.prepare_overlay(tmp, native_abi=False)
            wrapper = destination / 'scripts/run-limited.sh'
            wrapper.write_text(wrapper.read_text() + '\n# unexpected edit\n')
            with self.assertRaisesRegex(ValueError, 'modified'):
                k.prepare_overlay(tmp, native_abi=False)

    def test_vendor_expansion_late_config_uses_real_parser_after_gate_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = k.digest(k.SUB / 'scripts/vendor-modules.sh')
            destination, _ = k.prepare_overlay(root, native_abi=False)
            scripts = destination / 'scripts'
            (scripts / 'project-env.sh').write_text(
                'PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"\n'
                'K618="$BUILD_ROOT/k618"\nexport PROJECT_ROOT K618\n')
            # Execute the actual generated script. Its prerequisite deliberately
            # deletes configs, as the real Gate 4 resets/imports the soc tree.
            (scripts / 'gate4.sh').write_text(
                '#!/bin/bash\nset -eu\n'
                'rm -rf "$K618/soc/configs"\nmkdir -p "$K618/soc/configs"\n'
                'cp "$PROJECT_ROOT/kernel-6.18/"k618_sm6225_*.bzl "$K618/soc/configs/"\n'
                'printf \'canoe_config = {"CONFIG_QTI_BATTERY_CHARGER": "m", "CONFIG_QTI_PMIC_GLINK": "m", "CONFIG_TEST_SENTINEL": "y"}\\n\' > "$K618/soc/configs/canoe_perf.bzl"\n')
            (destination / 'kernel-6.18/k618_soc_stock_select.py').write_text(
                'print("drivers/power/supply/qti_battery_charger hmos-haptics/leds-qpnp-vibrator-ldo-tz")\n')
            # Run the integration's unchanged config parser on the exact config
            # argument passed to the vendor build, retaining all other options.
            (destination / 'kernel-6.18/k618_soc_build.sh').write_text(
                '#!/bin/bash\nset -eu\ncd "$K618/soc"\n'
                'python3 "$PROJECT_ROOT/kernel-6.18/k618_soc_kbuild.py" fragment "$PWD" "$1" > "$BUILD_ROOT/evaluated-fragment"\n')
            (destination / 'tools/tapas/module_coverage.py').write_text('')
            # This case isolates the charger fragment. Haptics staging and
            # output validation execute against real inputs in their tests.
            (destination / 'kernel-6.18/hmos_haptics_build.py').write_text('')
            source_configs = ','.join(str(destination / 'kernel-6.18' / name) for name in (
                'k618_sm6225_overrides.bzl', 'k618_sm6225_compat.bzl',
                'k618_sm6225_daily.bzl', 'k618_sm6225_power.bzl'))
            reference_spec = importlib.util.spec_from_file_location(
                'vendor_config_parser', destination / 'kernel-6.18/k618_soc_kbuild.py')
            parser = importlib.util.module_from_spec(reference_spec)
            reference_spec.loader.exec_module(parser)
            for power in ('0', '1'):
                with self.subTest(power=power):
                    selected = source_configs if power == '1' else source_configs.rsplit(',', 1)[0]
                    before = {'CONFIG_QTI_BATTERY_CHARGER': 'm', 'CONFIG_QTI_PMIC_GLINK': 'm',
                              'CONFIG_TEST_SENTINEL': 'y'}
                    before.update(parser.load_dicts(selected))
                    self.assertEqual(before['CONFIG_QTI_BATTERY_CHARGER'], 'n')
                    env = dict(os.environ, BUILD_ROOT=str(root), K618_LIMITS_VERIFIED='1',
                               SM6225_POWER=power)
                    subprocess.run(['bash', str(scripts / 'vendor-modules.sh')],
                                   check=True, capture_output=True, text=True, env=env)
                    after = parser.read_config(root / 'evaluated-fragment')
                    # The real fragment command disables OPLUS/HYBRIDSWAP flags.
                    expected = {key: ('n' if parser.vendor_only(key) else value)
                                for key, value in before.items()}
                    expected['CONFIG_QTI_BATTERY_CHARGER'] = 'm'
                    self.assertEqual(after, expected)
                    self.assertEqual(after['CONFIG_QTI_PMIC_GLINK'], 'm')
            self.assertEqual(k.digest(k.SUB / 'scripts/vendor-modules.sh'), original)
            self.assertFalse((k.SUB / 'kernel-6.18' / k.VENDOR_FRAGMENT).exists())

    def test_vendor_generated_script_and_fragment_drift_rejected(self):
        for name in ('scripts/vendor-modules.sh', 'kernel-6.18/' + k.VENDOR_FRAGMENT):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                destination, _ = k.prepare_overlay(tmp, native_abi=False)
                receipt = json.loads((destination / '.hmos-overlay.json').read_text())
                self.assertEqual(receipt['generated_scripts'][name], k.digest(destination / name))
                with (destination / name).open('a') as stream:
                    stream.write('\n# unexpected edit\n')
                with self.assertRaisesRegex(ValueError, 'modified'):
                    k.prepare_overlay(tmp, native_abi=False)

    def test_pinned_libclang_survives_sudo_environment_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            destination, _ = k.prepare_overlay(root, native_abi=False)
            scripts = destination / 'scripts'
            # Execute the real generated wrapper with simulated resource tools;
            # the fake sudo deliberately filters the parent LIBCLANG_PATH.
            (scripts / 'project-env.sh').write_text('export BUILD_ROOT\n')
            (scripts / 'cgroup-check.sh').write_text('#!/bin/sh\nexec "$@"\n')
            (scripts / 'gate4.sh').write_text('#!/bin/sh\nprintf "%s\\n" "$LIBCLANG_PATH"\n')
            lib = root / k.CLANG_LIB; lib.mkdir(parents=True)
            (lib / 'libclang.so').touch()
            fake = root / 'bin'; fake.mkdir()
            commands = {
                'id': '#!/bin/sh\nprintf "1000\\n"\n',
                'sudo': '#!/bin/sh\nif [ "$1" = -n ]; then exit 0; fi\nexec env -i PATH="$PATH" "$@"\n',
                'systemd-run': '#!/bin/sh\nwhile [ "$#" -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n',
            }
            for name, content in commands.items():
                path = fake / name; path.write_text(content); path.chmod(0o700)
            env = dict(os.environ, BUILD_ROOT=str(root), LIBCLANG_PATH='/wrong/host/lib',
                       PATH=str(fake) + os.pathsep + os.environ['PATH'])
            result = subprocess.run(['bash', str(scripts / 'run-limited.sh'), 'gate4'],
                                    env=env, check=True, capture_output=True, text=True)
            self.assertEqual(result.stdout.strip(), str(lib))
            (lib / 'libclang.so').unlink()
            result = subprocess.run(['bash', str(scripts / 'run-limited.sh'), 'gate4'],
                                    env=env, check=False, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn('Missing pinned bindgen libclang', result.stderr)
