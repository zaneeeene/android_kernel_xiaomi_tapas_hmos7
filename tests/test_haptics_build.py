# SPDX-License-Identifier: MIT
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


h = load('haptics_build', ROOT / 'tools/haptics_build.py')
k = load('kernel_stack', ROOT / 'tools/kernel_stack.py')


def synthetic_module(release='6.18-test', compatible='qcom,qpnp-vibrator-ldo-tz'):
    """A bounded ELF fixture, deliberately not a compiled kernel module."""
    names = b'\0.shstrtab\0.modinfo\0'
    info = (f'name=leds_qpnp_vibrator_ldo_tz\0vermagic={release} SMP\0'
            f'alias=of:N*T*C{compatible}C*\0depends=\0').encode()
    data = bytearray(64 + len(names) + len(info))
    data[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HH', data, 16, 1, 183)
    struct.pack_into('<Q', data, 40, len(data))
    struct.pack_into('<HHH', data, 58, 64, 3, 1)
    data[64:64 + len(names)] = names
    data[64 + len(names):] = info
    data.extend(bytes(64))
    data.extend(struct.pack('<IIQQQQIIQQ', 1, 3, 0, 0, 64, len(names), 0, 0, 1, 0))
    data.extend(struct.pack('<IIQQQQIIQQ', 11, 1, 0, 0, 64 + len(names), len(info), 0, 0, 1, 0))
    return data


class HapticsBuildTests(unittest.TestCase):
    def inputs(self, root):
        dest = root / 'inputs'
        h.materialize(dest, k.SUB)
        return dest

    def fixture(self, root):
        inputs = self.inputs(root)
        kernel = root / 'kernel'; kernel.mkdir()
        subprocess.run(['git', 'init', '-q', str(kernel)], check=True)
        subprocess.run(['git', '-C', str(kernel), '-c', 'user.name=Fixture',
                        '-c', 'user.email=fixture@invalid', 'commit', '--allow-empty', '-qm', 'fixture'], check=True)
        head = subprocess.check_output(['git', '-C', str(kernel), 'rev-parse', 'HEAD'], text=True).strip()
        spec = json.loads((inputs / 'source.json').read_text())
        spec['ack_commit'] = head
        # These fixtures test identity checks and config gating. Exact pinned
        # ACK header hashes are recorded/reviewed separately, not redefined by
        # the fixture as a compiler compatibility claim.
        for ref in spec['ack_reference']:
            path = kernel / ref['path']; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture: ' + ref['path'] + '\n')
            ref['sha256'] = h.digest(path)
        (inputs / 'source.json').write_text(json.dumps(spec))
        output = root / 'out'; output.mkdir()
        (output / '.config').write_text(''.join('CONFIG_' + key + '=' + values[0] + '\n'
                                              for key, values in spec['required_config'].items()))
        (output / 'Module.symvers').write_text('fixture-symbol-table\n')
        (output / 'include/config').mkdir(parents=True)
        (output / 'include/config/kernel.release').write_text('6.18-test\n')
        soc = root / 'soc'; soc.mkdir()
        return inputs, kernel, soc, output, root / 'haptics-source-receipt.json'

    def test_source_patch_is_pinned_and_generated_without_submodule_edits(self):
        original = h.digest(k.SUB / 'patches/tapas-extra' / h.SOURCE)
        with tempfile.TemporaryDirectory() as tmp:
            inputs = self.inputs(Path(tmp))
            spec = json.loads((inputs / 'source.json').read_text())
            self.assertEqual(h.digest(inputs / h.SOURCE), spec['output_sha256'])
            text = (inputs / h.SOURCE).read_text()
            self.assertIn('static void qpnp_vibrator_ldo_remove(', text)
            self.assertIn('#include <linux/platform_device.h>', text)
            self.assertIn('#include <linux/slab.h>', text)
            self.assertNotIn('of_get_named_gpio_flags(', text)
            self.assertIn('devm_gpio_request_one(', text)
            self.assertIn('GPIO vibrator successfully registered', text)
            self.assertNotIn('overdrive = %s', text)
            remove = text[text.index('static void qpnp_vibrator_ldo_remove('):]
            self.assertLess(remove.index('sysfs_remove_file('), remove.index('devm_led_classdev_unregister('))
            self.assertLess(remove.index('devm_led_classdev_unregister('), remove.index('mutex_destroy('))
            # Disabled regmap/timer paths are not silently turned into features.
            self.assertIn('#if 0\nstatic inline int qpnp_vib_ldo_poll_status', text)
        self.assertEqual(h.digest(k.SUB / 'patches/tapas-extra' / h.SOURCE), original)

    def test_wrong_carried_source_or_patch_fails_closed(self):
        for kind in ('source', 'patch'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); integration = root / 'integration'; spec = root / 'spec'
                shutil.copytree(h.SPEC, spec)
                (integration / 'patches/tapas-extra').mkdir(parents=True)
                shutil.copy2(k.SUB / 'patches/tapas-extra' / h.SOURCE,
                             integration / 'patches/tapas-extra' / h.SOURCE)
                path = (integration / 'patches/tapas-extra' / h.SOURCE if kind == 'source'
                        else next(spec.glob('*.patch')))
                path.write_text(path.read_text() + '\n/* changed */\n')
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    h.materialize(root / 'output', integration, spec)

    def test_prepare_receipts_and_real_registry_kbuild_only_select_one_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); args = self.fixture(root)
            inputs, kernel, soc, output, receipt = args
            (soc / h.MODULE).write_bytes(b'stale')
            result = h.prepare(*args)
            self.assertFalse((soc / h.MODULE).exists())
            self.assertFalse(result['module_compiled'])
            self.assertFalse(result['harmonyos7_runtime_verified'])
            self.assertEqual(json.loads(receipt.read_text()), result)
            self.assertEqual(h.prepare(*args), result)
            stock = root / 'stock.load'; stock.write_text(h.MODULE + '\ngoodix_fp.ko\nashmem.ko\n')
            selected = subprocess.run([sys.executable, str(k.SUB / 'kernel-6.18/k618_soc_stock_select.py'),
                                       str(soc), str(stock)], check=True, capture_output=True, text=True)
            self.assertEqual(selected.stdout.strip(), h.TARGET)
            subprocess.run([sys.executable, str(k.SUB / 'kernel-6.18/k618_soc_kbuild.py'),
                            'kbuild', str(soc), str(output / '.config'), str(output / '.config'), h.TARGET],
                           check=True, capture_output=True, text=True)
            build = (soc / 'Kbuild').read_text()
            self.assertEqual([line for line in build.splitlines() if line.startswith('obj-m')],
                             ['obj-m += leds-qpnp-vibrator-ldo-tz.o'])
            self.assertIn('hmos-haptics/leds-qpnp-vibrator-ldo-tz.o', build)
            self.assertNotIn('/home/', build)
            flags, = [line for line in build.splitlines() if line.startswith('CFLAGS_hmos-haptics/')]
            # The generic vendor generator suppresses warnings globally; this
            # one real source explicitly restores the strict flags last.
            self.assertNotIn('-Wno-', flags)
            self.assertIn('-Werror -Wmissing-prototypes -Wmissing-declarations', flags)
            self.assertNotIn('#define CONFIG_GPIOLIB', (soc / 'gen/autoconf_vendor.h').read_text())

    def test_real_kernel_options_and_headers_are_required(self):
        for kind in ('header', 'GPIOLIB', 'GPIOLIB_LEGACY', 'OF_GPIO', 'LEDS_CLASS', 'symvers', 'head'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                args = self.fixture(Path(tmp)); inputs, kernel, soc, output, receipt = args
                if kind == 'header':
                    (kernel / h.ABI_HEADERS[0]).write_text('changed')
                elif kind == 'symvers':
                    (output / 'Module.symvers').write_text('')
                elif kind == 'head':
                    subprocess.run(['git', '-C', str(kernel), '-c', 'user.name=Fixture',
                                    '-c', 'user.email=fixture@invalid', 'commit', '--allow-empty', '-qm', 'new'], check=True)
                else:
                    config = output / '.config'
                    config.write_text(config.read_text().replace('CONFIG_' + kind + '=y\n', ''))
                with self.assertRaises((ValueError, OSError)):
                    h.prepare(*args)
                self.assertFalse((soc / 'hmos-haptics/modules.bzl').exists())

    def test_generated_inputs_refuse_drift_and_unrecognized_directory(self):
        for name in (h.SOURCE, 'modules.bzl', 'unrecognized'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                args = self.fixture(Path(tmp)); soc = args[2]
                if name != 'unrecognized':
                    h.prepare(*args)
                    path = soc / 'hmos-haptics' / name
                    path.write_text(path.read_text() + '\nchanged\n')
                else:
                    (soc / 'hmos-haptics').mkdir()
                with self.assertRaisesRegex(ValueError, 'drift|unrecognized'):
                    h.prepare(*args)

    def test_overlay_hashes_every_haptics_build_input(self):
        for name in ('kernel-6.18/hmos_haptics_build.py', 'patches/hmos-haptics/source.json',
                     'patches/hmos-haptics/' + h.SOURCE):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                overlay, _ = k.prepare_overlay(tmp, native_abi=False)
                record = json.loads((overlay / '.hmos-overlay.json').read_text())
                self.assertEqual(record['generated_scripts'][name], h.digest(overlay / name))
                (overlay / name).write_text('changed')
                with self.assertRaisesRegex(ValueError, 'modified'):
                    k.prepare_overlay(tmp, native_abi=False)

    def test_verify_output_requires_real_elf_identity_release_and_compatible(self):
        for kind in ('valid', 'missing', 'wrong-arch', 'wrong-release', 'wrong-compatible', 'input-drift',
                     'failed-build', 'empty-vermagic', 'bad-shstr-bounds', 'unterminated-shstr'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); args = self.fixture(root); soc, output = args[2:4]
                h.prepare(*args)
                data = synthetic_module('wrong' if kind == 'wrong-release' else '6.18-test',
                                        'wrong' if kind == 'wrong-compatible' else 'qcom,qpnp-vibrator-ldo-tz')
                if kind == 'wrong-arch':
                    struct.pack_into('<H', data, 18, 62)
                if kind == 'empty-vermagic':
                    field = b'vermagic=6.18-test SMP\0'
                    data = data.replace(field, b'vermagic=\0' + bytes(len(field) - len(b'vermagic=\0')))
                if kind == 'bad-shstr-bounds':
                    section_offset = struct.unpack_from('<Q', data, 40)[0]
                    struct.pack_into('<Q', data, section_offset + 64 + 24, len(data) + 100)
                if kind == 'unterminated-shstr':
                    data[64 + len(b'\0.shstrtab\0.modinfo\0') - 1] = ord('x')
                if kind != 'missing':
                    (soc / h.MODULE).write_bytes(data)
                if kind == 'input-drift':
                    (output / '.config').write_text('changed')
                receipt = root / 'haptics-build-result.json'
                if kind == 'valid':
                    result = h.verify_output(soc, output, receipt, 0)
                    self.assertEqual(result['vendor_build_exit_code'], 0)
                    self.assertTrue(result['module_compiled'])
                    self.assertFalse(result['harmonyos7_runtime_verified'])
                else:
                    with self.assertRaises(ValueError):
                        h.verify_output(soc, output, receipt, 9 if kind == 'failed-build' else 0)
                    result = json.loads(receipt.read_text())
                    self.assertFalse(result['module_compiled'])
                    self.assertEqual(result['status'], 'module-verification-failed')

    def test_generated_vendor_route_orders_checks_and_preserves_failure_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); overlay, _ = k.prepare_overlay(root, native_abi=False)
            script = overlay / 'scripts/vendor-modules.sh'
            original = script.read_text()
            self.assertLess(original.index('scripts/gate4.sh'), original.index('hmos_haptics_build.py" prepare'))
            self.assertLess(original.index('hmos_haptics_build.py" prepare'), original.index('targets=$(python3'))
            self.assertLess(original.index('build_rc=$?'), original.index('hmos_haptics_build.py" verify-output'))
            self.assertLess(original.index('hmos_haptics_build.py" verify-output'), original.index('module_coverage.py'))
            self.assertIn('hung_task_enh', original)
            self.assertIn('mi_thermal_interface-tapas', original)
            self.assertIn(k.VENDOR_FRAGMENT, original)
            subprocess.run(['bash', '-n', str(script)], check=True)
            (overlay / 'scripts/project-env.sh').write_text('PROJECT_ROOT="' + str(overlay) + '"\n'
                                                          'K618="$BUILD_ROOT/k618"\nexport PROJECT_ROOT K618\n')
            (overlay / 'scripts/gate4.sh').write_text('#!/bin/bash\nmkdir -p "$K618/soc/configs"\n'
                                                     'echo gate4 >> "$BUILD_ROOT/order"\n')
            (overlay / 'kernel-6.18/hmos_haptics_build.py').write_text(
                'import os, pathlib, sys\n'
                'with (pathlib.Path(os.environ["BUILD_ROOT"]) / "order").open("a") as f: f.write(sys.argv[1] + "\\n")\n'
                'sys.exit(int(os.environ["PREPARE_RC" if sys.argv[1] == "prepare" else "VERIFY_RC"]))\n')
            (overlay / 'kernel-6.18/k618_soc_stock_select.py').write_text('print("' + h.TARGET + '")\n')
            (overlay / 'kernel-6.18/k618_soc_build.sh').write_text(
                '#!/bin/bash\necho build >> "$BUILD_ROOT/order"\nexit "$BUILD_RC"\n')
            (overlay / 'tools/tapas/module_coverage.py').write_text(
                'import os, pathlib\n'
                'with (pathlib.Path(os.environ["BUILD_ROOT"]) / "order").open("a") as f: f.write("coverage\\n")\n')
            for prepare_rc, build_rc, verify_rc, expected, order in (
                    (7, 0, 0, 7, ['gate4', 'prepare']),
                    (0, 9, 0, 9, ['gate4', 'prepare', 'build', 'verify-output', 'coverage']),
                    (0, 9, 8, 9, ['gate4', 'prepare', 'build', 'verify-output', 'coverage']),
                    (0, 0, 8, 8, ['gate4', 'prepare', 'build', 'verify-output', 'coverage']),
                    (0, 0, 0, 0, ['gate4', 'prepare', 'build', 'verify-output', 'coverage'])):
                with self.subTest(prepare=prepare_rc, build=build_rc, verify=verify_rc):
                    (root / 'order').unlink(missing_ok=True)
                    env = dict(os.environ, BUILD_ROOT=str(root), K618_LIMITS_VERIFIED='1',
                               PREPARE_RC=str(prepare_rc), BUILD_RC=str(build_rc), VERIFY_RC=str(verify_rc))
                    result = subprocess.run(['bash', str(script)], env=env, capture_output=True, text=True)
                    self.assertEqual(result.returncode, expected, result.stderr)
                    self.assertEqual((root / 'order').read_text().splitlines(), order)

    def test_gpio_error_and_state_control_flow_with_strict_host_c_harness(self):
        import re
        compiler = shutil.which('cc')
        if not compiler:
            self.skipTest('A C compiler is required for the active-function control-flow fixture')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); inputs = self.inputs(root)
            source = (inputs / h.SOURCE).read_text()
            functions = []
            for name in ('qpnp_vibrator_play_on', 'qpnp_vibrator_play_off', 'qpnp_vib_parse_dt',
                         'qpnp_vib_brightness_set', 'qpnp_vibrator_ldo_suspend'):
                matches = re.findall(r'static int ' + name + r'\(.*?^}', source, re.M | re.S)
                functions.append(matches[-1])
            # This harness executes the actual patched active function bodies.
            # API test doubles inject errors; this is not a kernel header or
            # Kbuild compatibility proof, and none ship in the build overlay.
            harness = r'''
#include <assert.h>
#include <stddef.h>
enum led_brightness { LED_OFF = 0, LED_FULL = 100 };
struct mutex { int locked; };
struct led_classdev { int unused; };
struct vib_ldo_chip { struct led_classdev cdev; struct mutex lock; int en_gpio; int state; };
struct device { void *of_node; void *data; };
static int gpio_error, gpio_value, lookup;
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define pr_err(...) ((void)0)
#define printk(...) ((void)0)
static int gpio_direction_output(unsigned gpio, int value) { (void)gpio; gpio_value = value; return gpio_error; }
static void mutex_lock(struct mutex *m) { assert(!m->locked); m->locked = 1; }
static void mutex_unlock(struct mutex *m) { assert(m->locked); m->locked = 0; }
static int of_get_named_gpio(void *node, const char *name, int index) { (void)node; (void)name; (void)index; return lookup; }
static int dev_err_probe(struct device *dev, int error, const char *fmt, ...) { (void)dev; (void)fmt; return error; }
static void *dev_get_drvdata(struct device *dev) { return dev->data; }
'''
            harness += '\n'.join(functions)
            harness += r'''
int main(void) {
    struct vib_ldo_chip chip = {0}; struct device dev = { .data = &chip };
    gpio_error = -5;
    assert(qpnp_vibrator_play_on(&chip) == -5);
    assert(qpnp_vib_brightness_set(&chip.cdev, LED_FULL) == -5);
    assert(chip.state == LED_OFF && gpio_value == 1);
    gpio_error = 0;
    assert(qpnp_vib_brightness_set(&chip.cdev, LED_FULL) == 0);
    assert(chip.state == LED_FULL && gpio_value == 1);
    gpio_error = -6;
    assert(qpnp_vibrator_ldo_suspend(&dev) == -6 && chip.state == LED_FULL);
    gpio_error = 0;
    assert(qpnp_vibrator_ldo_suspend(&dev) == 0 && chip.state == LED_OFF && gpio_value == 0);
    lookup = -517; assert(qpnp_vib_parse_dt(&dev, &chip) == -517);
    lookup = -22; assert(qpnp_vib_parse_dt(&dev, &chip) == -22);
    lookup = 23; assert(qpnp_vib_parse_dt(&dev, &chip) == 0 && chip.en_gpio == 23);
    return 0;
}
'''
            path = root / 'control-flow.c'; path.write_text(harness)
            subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', str(path),
                            '-o', str(root / 'control-flow')], check=True, capture_output=True, text=True)
            subprocess.run([str(root / 'control-flow')], check=True, capture_output=True, text=True)
