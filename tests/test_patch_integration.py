# SPDX-License-Identifier: MIT
"""Apply the real native series after the pinned bootstrap's KernelSU edits.

An offline sparse preimage fixture makes the regression run in every checkout.
When the locally cached ACK files are present (or HMOS_ACK_SPARSE_BASE names
one), a second test repeats the same actual git applications against all exact,
SHA-256 checked upstream files. Neither fixture executes kernel or donor code.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
STACK = ROOT / 'patches/linux-6.18'
SOURCE_FILES = {
    'ack_Kconfig': 'drivers/Kconfig',
    'ack_Makefile': 'drivers/Makefile',
    'ack_android_Kconfig': 'drivers/android/Kconfig',
    'ack_base.c': 'fs/proc/base.c',
    'ack_binder.c': 'drivers/android/binder.c',
    'ack_binder.h': 'include/uapi/linux/android/binder.h',
    'ack_binder_internal.h': 'drivers/android/binder_internal.h',
    'ack_fork.c': 'kernel/fork.c',
    'ack_sched.h': 'include/linux/sched.h',
    'ack_vmlinux_lds': 'arch/arm64/kernel/vmlinux.lds.S',
}


def run_git(tree, *args):
    return subprocess.run(['git', '-C', str(tree), *args], check=True,
                          text=True, capture_output=True).stdout


def write_preimages(tree, patches):
    """Merge independent old hunks before materializing the sparse preimage.

    A later delta to lines added by patch 0001 is not a base preimage. Pass
    only the independent access-token and HDF patch hunks here; patch 0002
    is then checked against the actual result of applying patch 0001.
    """
    if isinstance(patches, str):
        patches = [patches]
    files = {}
    for patch in patches:
        path = None
        old_position = None
        for line in patch.splitlines(keepends=True):
            if line.startswith('diff --git '):
                path = line.split()[2][2:]
                old_position = None
            elif line.startswith('--- /dev/null'):
                path = None
            elif line.startswith('@@ '):
                start = int(re.match(r'@@ -(\d+)', line).group(1))
                old_position = start - 1
            elif old_position is not None and path and line[:1] in (' ', '-'):
                lines = files.setdefault(path, [])
                while len(lines) <= old_position:
                    lines.append(None)
                content = line[1:]
                if lines[old_position] not in (None, content):
                    raise AssertionError('Overlapping preimage context disagrees')
                lines[old_position] = content
                old_position += 1
    for name, lines in files.items():
        destination = tree / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        text = ''.join(value if value is not None else
                       f'/* sparse preimage gap at line {i + 1} */\n'
                       for i, value in enumerate(lines))
        if name == 'drivers/Kconfig' and not re.search(r'endmenu\s*\Z', text):
            text += '\nendmenu\n'
        if name == 'drivers/Makefile' and 'CONFIG_S390' not in text:
            text += '\nobj-$(CONFIG_S390)\t\t+= s390/\n'
        destination.write_text(text)


def add_kernel_su(tree):
    """Reproduce k618_gki.sh's exact EOF append and endmenu substitution."""
    makefile = tree / 'drivers/Makefile'
    text = makefile.read_text()
    if 'kernelsu/' not in text:
        makefile.write_text(text + '\nobj-$(CONFIG_KSU) += kernelsu/\n')
    kconfig = tree / 'drivers/Kconfig'
    text = kconfig.read_text()
    if 'drivers/kernelsu/Kconfig' not in text:
        text, changes = re.subn(r'endmenu\s*\Z',
                               'source "drivers/kernelsu/Kconfig"\n\nendmenu\n', text)
        if changes != 1:
            raise AssertionError('KernelSU Kconfig bootstrap edit did not match')
        kconfig.write_text(text)


class NativePatchIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((STACK / 'series.json').read_text())
        self.patches = [STACK / record['path'] for record in self.manifest['patches']]

    def apply_and_verify(self, tree):
        run_git(tree, 'init', '-q')
        add_kernel_su(tree)
        for patch in self.patches:
            run_git(tree, 'apply', '--check', '--whitespace=error-all', str(patch))
            run_git(tree, 'apply', '--whitespace=error-all', str(patch))
        kconfig = (tree / 'drivers/Kconfig').read_text()
        makefile = (tree / 'drivers/Makefile').read_text()
        self.assertEqual(kconfig.count('source "drivers/kernelsu/Kconfig"'), 1)
        self.assertEqual(kconfig.count('source "drivers/accesstokenid/Kconfig"'), 1)
        self.assertEqual(makefile.count('obj-$(CONFIG_KSU) += kernelsu/'), 1)
        self.assertEqual(makefile.count('obj-$(CONFIG_ACCESS_TOKENID)'), 1)
        self.assertTrue((tree / 'drivers/accesstokenid/access_tokenid.c').is_file())
        self.assertIn('thread->sender_pid_nr = t->from_pid;',
                      (tree / 'drivers/android/binder.c').read_text())
        if any(patch.name.startswith('0003-') for patch in self.patches):
            self.assertEqual(kconfig.count('source "drivers/hdf/Kconfig"'), 1)
            self.assertEqual(makefile.count('obj-$(CONFIG_DRIVERS_HDF)'), 1)
            self.assertTrue((tree / 'drivers/hdf/khdf/manager/src/hdf_kevent.c').is_file())
            linker = (tree / 'arch/arm64/kernel/vmlinux.lds.S').read_text()
            self.assertIn('KEEP(*(.hdf.driver))', linker)
            self.assertEqual(linker.count('_hdf_drivers_start = .;'), 1)
            self.assertEqual(linker.count('_hdf_drivers_end = .;'), 1)

    def test_entire_series_applies_after_kernel_su_edits(self):
        with tempfile.TemporaryDirectory() as temporary:
            tree = Path(temporary)
            independent = [patch.read_text() for patch in self.patches
                           if patch.name.startswith(('0001-', '0003-'))]
            write_preimages(tree, independent)
            self.apply_and_verify(tree)

    def test_entire_series_applies_to_exact_ack_after_kernel_su_edits(self):
        configured = os.environ.get('HMOS_ACK_SPARSE_BASE')
        base = Path(configured) if configured else ROOT / 'work/native-abi/base'
        if not base.is_dir():
            if configured:
                self.fail('HMOS_ACK_SPARSE_BASE does not name a directory')
            self.skipTest('Exact ACK sparse cache unavailable; offline application test still runs')
        digests = json.loads((STACK / 'input-sha256.json').read_text())
        with tempfile.TemporaryDirectory() as temporary:
            tree = Path(temporary)
            for key, relative in SOURCE_FILES.items():
                source = base / relative
                self.assertTrue(source.is_file(), f'Missing exact ACK input: {relative}')
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digests[key],
                                 f'ACK source content changed: {relative}')
                destination = tree / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
            self.apply_and_verify(tree)

    def test_patch_digests_and_added_lines_have_no_trailing_whitespace(self):
        for record, patch in zip(self.manifest['patches'], self.patches):
            self.assertEqual(hashlib.sha256(patch.read_bytes()).hexdigest(), record['sha256'])
            for line_number, line in enumerate(patch.read_text().splitlines(), 1):
                if line.startswith('+') and not line.startswith('+++'):
                    self.assertEqual(line[1:], line[1:].rstrip(' \t'),
                                     f'{patch.name}:{line_number}: added trailing whitespace')
