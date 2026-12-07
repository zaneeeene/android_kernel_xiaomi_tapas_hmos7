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
        def visible_headers(unit):
            # Follow actual project includes, rather than accepting a matching
            # declaration in an unrelated header. Kernel preprocessor and API
            # correctness still require the real native build.
            seen = set()
            pending = [unit, 'drivers/hdf/config/hdf_config.h']
            while pending:
                path = pending.pop()
                if path in seen:
                    continue
                seen.add(path)
                for include in re.findall(r'^\s*#\s*include\s*[<\"]([^>\"]+)[>\"]', texts[path], re.M):
                    found = [name for name in headers if name == include or name.endswith('/' + include)]
                    if len(found) == 1:
                        pending.extend(found)
            return [headers[path] for path in seen if path in headers]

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
                declared = any(prototype.search(header) for header in visible_headers(unit))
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

    def test_actual_manager_extension_sees_its_callback_header(self):
        # Declarations only: compile the complete real translation unit, never
        # implement or execute kernel atomics in this host visibility test.
        linux = self.tree / 'host-only/linux'
        linux.mkdir(exist_ok=True)
        (linux / 'atomic.h').write_text(
            '#include <stdint.h>\ntypedef struct { int32_t counter; } atomic_t;\n'
            'int atomic_read(const atomic_t *value);\n'
            'void atomic_set(atomic_t *value, int counter);\n')
        directories = sorted({path.parent for path in self.hdf.rglob('*.h')})
        self.compile([self.hdf / 'framework/core/manager/src/devsvc_manager_ext.c'],
                     self.tree / 'devsvc_manager_ext.o',
                     ['-c', *['-I' + str(path) for path in directories]])
        source = self.files['drivers/hdf/framework/core/manager/src/devsvc_manager_ext.c'].decode()
        original = (source.replace('#include "devsvc_manager_ext.h"\n', '')
                    .replace('void DevSvcManagerExtRelease(struct HdfObject *inst)',
                             'void DevSvcManagerExtRelease(struct IDevSvcManager *inst)')
                    .replace('DevSvcManagerRelease(&instance->super.super);',
                             'DevSvcManagerRelease(inst);'))
        receipt = json.loads((PATCH.parent / 'hdf-core-source-sha256.json').read_text())
        entry = next(item for item in receipt['files'] if item['path'].endswith('/devsvc_manager_ext.c'))
        self.assertEqual(hashlib.sha256(original.encode()).hexdigest(),
                         entry['visible_declaration_adaptation']['before_sha256'])
        before = self.tree / 'original-devsvc-manager-ext.c'
        before.write_text(original)
        result = self.compile_result([before], self.tree / 'original-ext.o',
                                     ['-c', *['-I' + str(path) for path in directories]])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DevSvcManagerExtCreate', result.stderr)
        self.assertIn('DevSvcManagerExtRelease', result.stderr)
        self.assertRegex(result.stderr, r'-W(?:error=)?missing-prototypes')

    def test_actual_kernel_profile_input_has_strict_fallthrough_annotations(self):
        # Minimal standard-C type/macro declarations for the actual secure C
        # kernel profile. No Linux API operation or kernel runtime is imitated.
        linux = self.tree / 'host-only/linux'
        linux.mkdir(exist_ok=True)
        (linux / 'kernel.h').write_text(
            '#include <stddef.h>\n#include <stdint.h>\n#include <stdbool.h>\n'
            '#include <stdarg.h>\n#include <string.h>\n#include <stdlib.h>\n'
            '#include <limits.h>\n'
            '#define fallthrough __attribute__((__fallthrough__))\n')
        (linux / 'module.h').write_text('#define EXPORT_SYMBOL(name)\n')
        (linux / 'ctype.h').write_text('#include <ctype.h>\n')
        (linux / 'stdarg.h').write_text('#include <stdarg.h>\n')
        self.compile([self.hdf / 'securec/src/secureinput_a.c'],
                     self.tree / 'secureinput-kernel.o',
                     ['-c', '-Wimplicit-fallthrough', '-DSECUREC_IN_KERNEL=1'])
        path = 'drivers/hdf/securec/src/input.inl'
        source = self.files[path].decode()
        annotation = '#if SECUREC_IN_KERNEL\n                fallthrough;\n#endif\n'
        self.assertEqual(source.count(annotation), 2)
        original = source.replace(annotation, '')
        receipt = json.loads((PATCH.parent / 'hdf-core-source-sha256.json').read_text())
        entry = next(item for item in receipt['files'] if item['path'] == path)
        self.assertEqual(hashlib.sha256(original.encode()).hexdigest(),
                         entry['visible_declaration_adaptation']['before_sha256'])
        previous = self.tree / 'original-input'
        previous.mkdir(exist_ok=True)
        before_source = previous / 'secureinput_a.c'
        before_source.write_bytes(self.files['drivers/hdf/securec/src/secureinput_a.c'])
        (previous / 'input.inl').write_text(original)
        version = subprocess.run(self.compiler + ['--version'], text=True, capture_output=True,
                                 check=True, timeout=10).stdout.lower()
        # GCC's default level accepts comments; level 5, like Clang's strict
        # warning, requires an actual annotation rather than a comment.
        warning = '-Wimplicit-fallthrough' if 'clang' in version else '-Wimplicit-fallthrough=5'
        result = self.compile_result([before_source], self.tree / 'original-input.o',
                                     ['-c', warning, '-DSECUREC_IN_KERNEL=1'])
        self.assertNotEqual(result.returncode, 0)
        self.assertRegex(result.stderr, r'-W(?:error=)?implicit-fallthrough')
        # The nonkernel preprocessed real source remains identical.
        before, after = self.tree / 'input-before.i', self.tree / 'input-after.i'
        self.compile([before_source], before, ['-E', '-P'])
        self.compile([self.hdf / 'securec/src/secureinput_a.c'], after, ['-E', '-P'])
        self.assertEqual(before.read_bytes(), after.read_bytes())

    def test_actual_service_status_and_config_getter_see_their_declarations(self):
        directories = sorted({path.parent for path in self.hdf.rglob('*.h')})
        flags = ['-I' + str(path) for path in directories]
        for relative in ('framework/core/shared/src/service_status.c',
                         'framework/core/common/src/buildin_config_entry.c'):
            with self.subTest(source=relative):
                self.compile([self.hdf / relative], self.tree / (Path(relative).stem + '.o'),
                             ['-c', *flags])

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
