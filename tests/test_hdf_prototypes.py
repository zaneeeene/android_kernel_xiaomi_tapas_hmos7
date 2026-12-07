# SPDX-License-Identifier: MIT
"""Compile real HDF SBuf sources with strict diagnostics on both branches.

The compiler tests use the imported headers, actual serializer and secure C.
Host-only fixtures provide C types, allocation and logging. The accompanying
77-unit source audit and __KERNEL__ host fixture are deliberately separate
from an actual kernel compile.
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
PATCH = ROOT / 'patches/linux-6.18/0003-hdf-core-6.18.patch'


def uncomment(source):
    return re.sub(r'/\*.*?\*/|//[^\n]*', lambda match: '\n' * match.group().count('\n'),
                  source, flags=re.S)


def external_definitions(source):
    """Inspect the selected source's ordinary column-zero C definitions."""
    pattern = re.compile(r'^(?!static\b|typedef\b)([A-Za-z_][\w \t*]*?)'
                         r'([A-Za-z_]\w*)\(([^;{}]*?)\)\s*\n\{', re.M)
    for match in pattern.finditer(source):
        yield match, match.group(2)


class HdfPrototypeSourceAuditTests(unittest.TestCase):
    def test_all_selected_units_have_project_declarations_for_external_definitions(self):
        files = added_files(PATCH.read_text())
        makefile = files['drivers/hdf/Makefile'].decode()
        units = ['drivers/hdf/' + name + '.c'
                 for name in re.findall(r'^\t(\S+)\.o(?: \\)?$', makefile, re.M)]
        self.assertEqual(len(units), 77)
        texts = {name: uncomment(data.decode()) for name, data in files.items()
                 if name.endswith(('.h', '.c'))}
        headers = {name: source for name, source in texts.items() if name.endswith('.h')}
        securec = texts['drivers/hdf/securec/src/securecutil.h']
        self.assertIn('#define SECUREC_INLINE static inline', securec)
        self.assertIn('#define SECUREC_INLINE static', securec)
        inspected = 0
        for unit in units:
            source = texts[unit]
            for match, name in external_definitions(source):
                inspected += 1
                # These are genuinely static after macro expansion.
                if match.group(1).strip().startswith('SECUREC_INLINE'):
                    continue
                if name in ('wctomb', 'mbtowc') and unit.endswith('/securecutil.c'):
                    # Both definitions are within this non-kernel Android block.
                    self.assertIn('#if defined(ANDROID) && !defined(SECUREC_CLOSE_ANDROID_HANDLE)', source)
                    self.assertIn('#define SECUREC_HAVE_WCTOMB 0', securec)
                    self.assertIn('#define SECUREC_HAVE_MBTOWC 0', securec)
                    continue
                prototype = re.compile(r'\b' + re.escape(name) + r'\s*\([^;{}]*?\)\s*'
                                       r'(?:__attribute__\(\([^;]*?\)\)\s*)?;')
                previous = prototype.search(source[:match.start()])
                declared = any(prototype.search(header) for header in headers.values())
                self.assertTrue(previous or declared, unit + ': missing prototype for ' + name)
        # Guard against an accidentally vacuous scanner. Conditional source
        # coverage and include visibility still require the real compiler.
        self.assertGreater(inspected, 350)


class HdfPrototypeCompileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = added_files(PATCH.read_text())
        cls.compiler = shlex.split(os.environ.get('CC', 'cc'))
        if not cls.compiler or shutil.which(cls.compiler[0]) is None:
            raise unittest.SkipTest('Host C compiler unavailable; kernel compile still required')
        cls.temporary = tempfile.TemporaryDirectory(prefix='hdf-prototypes-')
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.tree = Path(cls.temporary.name)
        for relative, data in cls.files.items():
            destination = cls.tree / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        shim = cls.tree / 'host-only'
        shim.mkdir()
        (shim / 'hdf_types.h').write_text(
            '#include <stdint.h>\n#include <stdbool.h>\n#include <stddef.h>\n#include <string.h>\n')
        (shim / 'hdf_log_adapter.h').write_text(''.join(
            '#define HDF_LOG' + level + '_WRAPPER(...) ((void)0)\n' for level in 'VDIWE'))
        cls.hdf = cls.tree / 'drivers/hdf'
        include_dirs = [shim, cls.hdf / 'inner_api/utils', cls.hdf / 'inner_api/osal/shared',
                        cls.hdf / 'framework/utils/include', cls.hdf / 'securec/include',
                        cls.hdf / 'securec/src']
        cls.flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                     '-Wmissing-prototypes', '-Wmissing-declarations',
                     '-Werror=implicit-function-declaration']
        cls.flags += ['-I' + str(path) for path in include_dirs]

    def compile_result(self, sources, output, extra=(), defines=('__LITEOS__',)):
        return subprocess.run(self.compiler + self.flags
                              + ['-D' + name for name in defines] + list(extra)
                              + [str(path) for path in sources] + ['-o', str(output)],
                              capture_output=True, text=True, timeout=60)

    def compile(self, sources, output, extra=(), defines=('__LITEOS__',)):
        result = self.compile_result(sources, output, extra, defines)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_actual_sbuf_translation_unit_has_strict_previous_prototypes(self):
        self.compile([self.hdf / 'framework/utils/src/hdf_sbuf.c'],
                     self.tree / 'hdf_sbuf.o', ['-c'])

    def test_actual_kernel_sbuf_branch_has_no_unused_user_constructor(self):
        # Do not define __LITEOS__: native Kbuild takes the __KERNEL__ branch.
        self.compile([self.hdf / 'framework/utils/src/hdf_sbuf.c'],
                     self.tree / 'kernel_sbuf.o', ['-c'], defines=('__KERNEL__',))

    def original_sbuf_source(self):
        source = (self.hdf / 'framework/utils/src/hdf_sbuf.c').read_text()
        begin = ('/* Linux uses the raw constructors directly; this lookup is non-kernel only. */\n'
                 '#ifndef __KERNEL__\n')
        end = '#endif /* !__KERNEL__ */\n'
        self.assertEqual(source.count(begin), 1)
        self.assertEqual(source.count(end), 1)
        original = source.replace(begin, '').replace(end, '')
        receipt = json.loads((PATCH.parent / 'hdf-core-source-sha256.json').read_text())
        entry = next(item for item in receipt['files']
                     if item['path'] == 'drivers/hdf/framework/utils/src/hdf_sbuf.c')
        self.assertEqual(hashlib.sha256(original.encode()).hexdigest(), entry['source_sha256'])
        return original

    def test_original_kernel_sbuf_branch_reproduces_native_unused_function_error(self):
        original = self.tree / 'original_kernel_sbuf.c'
        original.write_text(self.original_sbuf_source())
        result = self.compile_result([original], self.tree / 'original_kernel_sbuf.o',
                                     ['-c'], defines=('__KERNEL__',))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('HdfSbufConstructorGet', result.stderr)
        self.assertRegex(result.stderr, r'-W(?:error=)?unused-function')

    def test_non_kernel_preprocessed_sbuf_is_unchanged(self):
        original = self.tree / 'original_non_kernel_sbuf.c'
        original.write_text(self.original_sbuf_source())
        source = self.hdf / 'framework/utils/src/hdf_sbuf.c'
        # Compare both LiteOS and the ordinary user branch, including its
        # loader code. These are token checks, not userspace runtime proof.
        for defines in (('__LITEOS__',), ()):
            with self.subTest(defines=defines):
                before, after = self.tree / 'before.i', self.tree / 'after.i'
                self.compile([original], before, ['-E', '-P'], defines=defines)
                self.compile([source], after, ['-E', '-P'], defines=defines)
                self.assertEqual(before.read_bytes(), after.read_bytes())

    def test_generated_entry_point_uses_a_real_declaration_without_editing_generated_c(self):
        header = self.hdf / 'config/hdf_config.h'
        makefile = self.files['drivers/hdf/Makefile'].decode()
        self.assertIn('ccflags-y += -include $(srctree)/drivers/hdf/config/hdf_config.h', makefile)
        self.compile([self.hdf / 'config/hdf_config_hex.c'], self.tree / 'config.o',
                     ['-c', '-include', str(header)])

    def test_existing_case_sensitive_entry_points_link_and_keep_real_behavior(self):
        caller = self.tree / 'compatibility.c'
        caller.write_text(r'''
#include <assert.h>
#include <stdlib.h>
#include "hdf_sbuf.h"
#include "osal_mem.h"
void *OsalMemAlloc(size_t n) { return malloc(n); }
void *OsalMemCalloc(size_t n) { return calloc(1, n); }
void OsalMemFree(void *p) { free(p); }
int main(void)
{
    struct HdfSBuf *sbuf = HdfSBufObtainDefaultSize();
    const char16_t text[] = { 'x', 0 };
    uint64_t value = 0;
    assert(sbuf != NULL && HdfSbufGetCapacity(sbuf) == 256);
    assert(HdfSbufWriteUint64(sbuf, UINT64_C(0x123456789abcdef0)));
    assert(HdfSbufReadUint64(sbuf, &value) && value == UINT64_C(0x123456789abcdef0));
    /* Raw SBuf does not implement UTF-16: both existing spellings must
     * retain the real unsupported result rather than fabricate success. */
    assert(!HdfSBufWriteString16(sbuf, text, 1));
    assert(!HdfSbufWriteString16(sbuf, text, 1));
    HdfSBufRecycle(sbuf);
    return 0;
}
''')
        executable = self.tree / 'compatibility'
        self.compile([self.hdf / 'framework/utils/src/hdf_sbuf.c',
                      self.hdf / 'framework/utils/src/hdf_sbuf_impl_raw.c',
                      self.hdf / 'securec/src/memcpy_s.c',
                      self.hdf / 'securec/src/memset_s.c', caller], executable)
        result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
