# SPDX-License-Identifier: MIT
"""Inactive patch and host metadata checks; no kernel or hardware execution."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERIES = ROOT / 'patches/audio'


def added_header():
    text = (SERIES / '0002-preserve-five-value-rx-iir-controls.patch').read_text()
    section = text.split('+++ b/asoc/codecs/bolero/rx-macro-iir-controls.h\n', 1)[1]
    section = section.split('--- a/', 1)[0]
    return ''.join(line[1:] for line in section.splitlines(True)
                   if line.startswith('+') and not line.startswith('+++'))


class AudioMixerTests(unittest.TestCase):
    def test_manifest_pins_inactive_scope_and_patch_bytes(self):
        record = json.loads((SERIES / 'series.json').read_text())
        self.assertEqual(record['source_commit'], 'c984ff8cfa146433289d8a3f26bd10bdc4192cf8')
        self.assertEqual(record['ack_commit'], 'ff4a6c3bb0f471a9dd186293a47b62c83829b97d')
        self.assertEqual(record['status'], 'inactive-source-reviewed-candidate')
        self.assertFalse(record['enabled_in_audio_build'])
        self.assertFalse(record['verification']['compiled_kernel_audio'])
        self.assertFalse(record['verification']['harmonyos7_runtime_verified'])
        self.assertFalse(record['verification']['hdi_verified'])
        for item in record['patches']:
            path = SERIES / item['path']
            self.assertEqual(path.parent, SERIES)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), item['sha256'])
        self.assertEqual(len(record['upstream_files']), 5)
        for item in record['upstream_files']:
            self.assertRegex(item['sha256'], r'^[a-f0-9]{64}$')
            self.assertRegex(item['after_series_sha256'], r'^[a-f0-9]{64}$')
            self.assertIn(record['source_commit'], item['url'])
        self.assertTrue(any('maximum255' in item for item in record['unresolved']))

    def test_scalar_patch_only_changes_private_type_at_reviewed_single_handlers(self):
        text = (SERIES / '0001-use-actual-scalar-mixer-private-types.patch').read_text()
        removed = [line[1:] for line in text.splitlines() if line.startswith('-') and not line.startswith('---')]
        added = [line[1:] for line in text.splitlines() if line.startswith('+') and not line.startswith('+++')]
        self.assertEqual(sum('struct soc_multi_mixer_control' in line for line in removed), 20)
        self.assertEqual([line.replace('struct soc_multi_mixer_control', 'struct soc_mixer_control')
                          for line in removed], added)
        record = json.loads((SERIES / 'series.json').read_text())
        self.assertEqual(len(record['scalar_functions']), 11)
        self.assertEqual(sum(item['type_occurrences_changed'] for item in record['scalar_functions']), 20)
        self.assertNotIn('#define soc_multi_mixer_control', text)

    def test_ten_controls_keep_actual_names_selectors_and_five_value_range(self):
        text = (SERIES / '0002-preserve-five-value-rx-iir-controls.patch').read_text()
        changed = re.findall(r'^\+\s*RX_MACRO_IIR_BAND_CONTROL\("(IIR([01]) Band([1-5]))", '
                             r'IIR([01]), BAND([1-5])\),$', text, re.M)
        self.assertEqual(len(changed), 10)
        self.assertEqual({row[0] for row in changed}, {f'IIR{iir} Band{band}'
                                                      for iir in range(2) for band in range(1, 6)})
        for _, iir, band, iir_arg, band_arg in changed:
            self.assertEqual((iir, band), (iir_arg, band_arg))
        header = added_header()
        self.assertNotIn('soc_multi_mixer_control', header)
        self.assertNotIn('snd_soc_info_volsw', header)
        self.assertNotIn('SKIP_CHECK', header)
        self.assertNotIn('uinfo->access', header)
        self.assertNotRegex(header, r'(?m)^\s*\.count\s*=')
        self.assertIn('.access = SNDRV_CTL_ELEM_ACCESS_READWRITE', header)
        self.assertIn('RX_MACRO_SIDETONE_IIR_COEFF_MAX RX_MACRO_IIR_BAND_VALUES', text)

    def compile_header_fixture(self, capacity=128, count=5):
        compiler = shutil.which('cc')
        if not compiler:
            self.skipTest('Host C compiler unavailable; kernel compile is not exercised')
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for name in ('linux', 'sound'):
            (root / name).mkdir()
        (root / 'linux/build_bug.h').write_text('#define BUILD_BUG_ON(c) _Static_assert(!(c), "array capacity")\n')
        (root / 'linux/kernel.h').write_text('#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))\n')
        # Host-only field scaffolding, not an imitation of a loadable driver or
        # proof of the actual kernel structure layout. Compile the actual new
        # info callback/constructor bytes from the patch against these fields.
        (root / 'sound/control.h').write_text(f'''
#define SNDRV_CTL_ELEM_TYPE_INTEGER 2
#define SNDRV_CTL_ELEM_IFACE_MIXER 2
#define SNDRV_CTL_ELEM_ACCESS_READWRITE 3
struct snd_kcontrol {{ unsigned long private_value; }};
struct snd_ctl_elem_value {{ union {{ struct {{ long value[{capacity}]; }} integer; }} value; }};
struct snd_ctl_elem_info {{ unsigned int type, count, access; union {{ struct {{ long min, max, step; }} integer; }} value; }};
struct snd_kcontrol_new {{ unsigned int iface; const char *name; unsigned int access, count;
 int (*info)(struct snd_kcontrol *, struct snd_ctl_elem_info *);
 int (*get)(struct snd_kcontrol *, struct snd_ctl_elem_value *);
 int (*put)(struct snd_kcontrol *, struct snd_ctl_elem_value *);
 unsigned long private_value; }};
''')
        header = added_header().replace('#define RX_MACRO_IIR_BAND_VALUES 5',
                                        '#define RX_MACRO_IIR_BAND_VALUES ' + str(count))
        (root / 'adapter.h').write_text(header)
        # Callback placeholders reject operations; this fixture only exercises
        # info, selector identity, access metadata and array-capacity checks.
        source = '''
#include <stddef.h>
#include "adapter.h"
static int rx_macro_iir_band_audio_mixer_get(struct snd_kcontrol *k, struct snd_ctl_elem_value *v) { return -95; }
static int rx_macro_iir_band_audio_mixer_put(struct snd_kcontrol *k, struct snd_ctl_elem_value *v) { return -95; }
enum { IIR0, IIR1 };
enum { BAND1, BAND2, BAND3, BAND4, BAND5 };
static const struct snd_kcontrol_new controls[] = {
'''
        source += ''.join(f' RX_MACRO_IIR_BAND_CONTROL("IIR{iir} Band{band}", IIR{iir}, BAND{band}),\n'
                          for iir in range(2) for band in range(1, 6))
        source += '''
};
int main(void) {
 for (unsigned int i = 0; i < 10; i++) {
  struct snd_ctl_elem_info info = { .type = 99, .count = 99, .access = 0x55,
                                  .value.integer = { .min = -1, .max = -1, .step = -1 } };
  struct snd_kcontrol k = { .private_value = controls[i].private_value };
  const struct rx_macro_iir_band_control *selector = (const void *)k.private_value;
  if (controls[i].info(&k, &info)) return 1;
  if (info.type != SNDRV_CTL_ELEM_TYPE_INTEGER || info.count != 5 ||
      info.value.integer.min || info.value.integer.max != 255 || info.value.integer.step) return 2;
  if (info.access != 0x55) return 3;
  if (controls[i].access != SNDRV_CTL_ELEM_ACCESS_READWRITE || controls[i].count) return 4;
  if (selector->iir != i / 5 || selector->band != i % 5) return 5;
  if (controls[i].get != rx_macro_iir_band_audio_mixer_get ||
      controls[i].put != rx_macro_iir_band_audio_mixer_put) return 6;
 }
 return 0;
}
'''
        (root / 'fixture.c').write_text(source)
        result = subprocess.run([compiler, '-std=c11', '-Wall', '-Werror', '-Wno-unused-parameter',
                                 '-I', str(root), str(root / 'fixture.c'), '-o', str(root / 'fixture')],
                                capture_output=True, text=True)
        return root, result

    def test_actual_new_metadata_callback_keeps_five_values_and_scalar_element(self):
        root, result = self.compile_header_fixture()
        self.assertEqual(result.returncode, 0, result.stderr)
        executed = subprocess.run([str(root / 'fixture')], check=False)
        self.assertEqual(executed.returncode, 0)

    def test_compile_time_guard_rejects_too_small_value_array_or_zero_count(self):
        for capacity, count in ((4, 5), (128, 0)):
            _, result = self.compile_header_fixture(capacity, count)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('array capacity', result.stderr)


if __name__ == '__main__':
    unittest.main()
