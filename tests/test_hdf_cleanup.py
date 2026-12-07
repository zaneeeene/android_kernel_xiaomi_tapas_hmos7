# SPDX-License-Identifier: MIT
"""Strict-compile the real HDF destructor and preserve its cleanup sequence.

The fixture supplies only the node fields and dependency callbacks used by the
extracted function. It does not implement a kernel or prove HDF runtime behavior.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

from test_hdf_stack import added_files

ROOT = Path(__file__).resolve().parents[1]
STACK = ROOT / 'patches/linux-6.18'
PATH = 'drivers/hdf/framework/core/host/src/hdf_device_node.c'
ANNOTATION = '#ifdef __KERNEL__\n            fallthrough;\n#endif\n'


def destructor(source):
    start = source.index('void HdfDeviceNodeDestruct(')
    brace = source.index('{', start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end] + '\n'


class HdfCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = added_files((STACK / '0003-hdf-core-6.18.patch').read_text())
        cls.source = cls.files[PATH].decode()
        cls.compiler = shlex.split(os.environ.get('CC', 'cc'))
        if not cls.compiler or shutil.which(cls.compiler[0]) is None:
            raise unittest.SkipTest('Host C compiler unavailable; kernel compilation remains required')

    def fixture(self, source):
        header = self.files['drivers/hdf/inner_api/host/shared/hdf_device_node.h'].decode()
        enum = re.search(r'enum DevNodeStaus\s*\{[^}]+\};', header).group()
        return r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
/* Exact supported-compiler expansion from pinned compiler_attributes.h. */
#define fallthrough __attribute__((__fallthrough__))
#define HDF_LOGI(...) ((void)0)
struct HdfDeviceNode {
    int devStatus;
    void *token, *powerToken;
    char *servName;
    const char *servInfo, *interfaceDesc;
    char *driverName;
};
static int log_values[16], used;
static char identities[6];
static void HdfDeviceUnlaunchNode(struct HdfDeviceNode *node)
{ log_values[used++] = 100; node->devStatus = 1; }
static void HdfDeviceTokenFreeInstance(void *value)
{ assert(value == &identities[0]); log_values[used++] = 1; }
static void PowerStateTokenFreeInstance(void *value)
{ assert(value == &identities[1]); log_values[used++] = 2; }
static void OsalMemFree(void *value)
{
    int i;
    for (i = 2; i < 6; ++i) {
        if (value == &identities[i]) { log_values[used++] = i + 1; return; }
    }
    assert(0);
}
void HdfDeviceNodeDestruct(struct HdfDeviceNode *node);
''' + enum + '\n' + destructor(source) + r'''
#line 1 "cleanup-fixture-main"
int main(void)
{
    int state, i;
    for (state = -1; state <= DEVNODE_LAUNCHED; ++state) {
        struct HdfDeviceNode node = { state, &identities[0], &identities[1],
            &identities[2], &identities[3], &identities[4], &identities[5] };
        used = 0;
        HdfDeviceNodeDestruct(&node);
        if (state == DEVNODE_INITED || state == DEVNODE_LAUNCHED) {
            int offset = state == DEVNODE_LAUNCHED ? 1 : 0;
            assert(used == 6 + offset);
            if (offset) assert(log_values[0] == 100);
            for (i = 0; i < 6; ++i) assert(log_values[i + offset] == i + 1);
            assert(!node.token && !node.powerToken && !node.servName);
            assert(!node.servInfo && !node.interfaceDesc);
        } else {
            assert(used == 0);
        }
    }
    used = 0;
    HdfDeviceNodeDestruct(NULL);
    assert(used == 0);
    return 0;
}
'''

    def compile(self, source, path, *flags):
        return subprocess.run(self.compiler + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                              '-Wimplicit-fallthrough', '-Wmissing-prototypes',
                              '-Wmissing-declarations'] + list(flags)
                              + ['-x', 'c', '-', '-o', str(path)], input=self.fixture(source),
                              capture_output=True, text=True, timeout=30)

    def test_annotation_preserves_launched_and_initialized_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / 'cleanup'
            result = self.compile(self.source, executable, '-D__KERNEL__')
            self.assertEqual(result.returncode, 0, result.stderr)
            subprocess.run([str(executable)], check=True, timeout=10)

    def test_original_function_reproduces_strict_fallthrough_diagnostic(self):
        self.assertEqual(self.source.count(ANNOTATION), 1)
        original = self.source.replace(ANNOTATION, '')
        receipt = json.loads((STACK / 'hdf-core-source-sha256.json').read_text())
        entry = next(item for item in receipt['files'] if item['path'] == PATH)
        self.assertEqual(hashlib.sha256(original.encode()).hexdigest(),
                         entry['fallthrough_adaptation']['before_sha256'])
        with tempfile.TemporaryDirectory() as tmp:
            result = self.compile(original, Path(tmp) / 'original', '-D__KERNEL__')
            self.assertNotEqual(result.returncode, 0)
            self.assertRegex(result.stderr, r'-W(?:error=)?implicit-fallthrough')

    def test_nonkernel_preprocessed_function_is_identical(self):
        original = self.source.replace(ANNOTATION, '')
        with tempfile.TemporaryDirectory() as tmp:
            before, after = Path(tmp) / 'before.i', Path(tmp) / 'after.i'
            for source, target in ((original, before), (self.source, after)):
                result = self.compile(source, target, '-E', '-P')
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(before.read_bytes(), after.read_bytes())


if __name__ == '__main__':
    unittest.main()
