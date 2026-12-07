# SPDX-License-Identifier: MIT
"""Host-only PM guest parsers, wire serialization and admission refusal.

The guest's kernel/ioctl/sysfs paths are never called by the parser harness.
Synthetic byte vectors are parser inputs, not an HDF event producer or runtime
evidence. Normal-main invocations deliberately fail its first admission check.
"""
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tests/native/hdf-pm-selftest.c'
NONCE = '0123456789abcdef0123456789abcdef'

HARNESS = r'''
#define main uncalled_guest_main
#include "hdf-pm-selftest.c"
#undef main
#include <assert.h>

static void Events(void)
{
    unsigned char good[32] = { EVENT_FIXTURE };
    unsigned char bytes[33];
    uint64_t token = 0;
    assert(decode_pm_event(good, sizeof(good), 0, &token));
    assert(token == UINT64_C(0x0123456789abcdef));
    for (size_t length = 0; length < sizeof(good); ++length)
        assert(!decode_pm_event(good, length, 0, &token));
    memcpy(bytes, good, sizeof(good));
    bytes[32] = 0;
    assert(!decode_pm_event(bytes, sizeof(bytes), 0, &token));
    assert(!decode_pm_event(good, sizeof(good), 1, &token));
    assert(!decode_pm_event(good, sizeof(good), 2, &token));
    /* Prefix, class, ID, reserved, null-string marker: fail each field. */
    const size_t offsets[] = {0, 4, 20, 24, 28};
    for (size_t i = 0; i < sizeof(offsets) / sizeof(offsets[0]); ++i) {
        memcpy(bytes, good, sizeof(good));
        bytes[offsets[i]] ^= 1;
        token = UINT64_MAX;
        assert(!decode_pm_event(bytes, sizeof(good), 0, &token));
        assert(token == UINT64_MAX);
    }
    memcpy(bytes, good, sizeof(good));
    memset(bytes + 12, 0, 8);
    assert(!decode_pm_event(bytes, sizeof(good), 0, &token));
    bytes[20] = 2;
    assert(decode_pm_event(bytes, sizeof(good), 2, &token) && token == 0);
    bytes[12] = 1;
    assert(!decode_pm_event(bytes, sizeof(good), 2, &token));
}

static void Ack(void)
{
    unsigned char bytes[8];
    serialize_ack(UINT64_C(0x0123456789abcdef), bytes);
    for (size_t i = 0; i < sizeof(bytes); ++i)
        printf("%02x", bytes[i]);
    putchar('\n');
}

static bool Args(const char *input, const char *nonce)
{
    char line[512];
    assert(strlen(input) < sizeof(line));
    strcpy(line, input);
    return bootargs_valid(line, nonce);
}

static void Boot(void)
{
    const char *nonce = "0123456789abcdef0123456789abcdef";
    const char *good = "console=ttyAMA0 hmos.disposable_vm=1 "
        "hmos.hdf_pm_test=0123456789abcdef0123456789abcdef suspend.pm_test_delay=0\n";
    assert(Args(good, nonce));
    assert(!Args(good, "compile-only-unconfigured"));
    assert(!Args(good, "0123456789abcdef0123456789abcdeF"));
    assert(!Args(good, "0123456789abcdef0123456789abcdeg"));
    assert(!Args("hmos.disposable_vm=1 suspend.pm_test_delay=0", nonce));
    assert(!Args("hmos.disposable_vm=1 hmos.hdf_pm_test=wrong suspend.pm_test_delay=0", nonce));
    assert(!Args("hmos.disposable_vm=10 hmos.hdf_pm_test=0123456789abcdef0123456789abcdef "
                 "suspend.pm_test_delay=0", nonce));
    assert(!Args("hmos.disposable_vm=1 hmos.hdf_pm_test=0123456789abcdef0123456789abcdef "
                 "suspend.pm_test_delay=5", nonce));
    assert(!Args("hmos.disposable_vm=1 hmos.disposable_vm=1 "
                 "hmos.hdf_pm_test=0123456789abcdef0123456789abcdef suspend.pm_test_delay=0", nonce));
    assert(!Args("hmos.disposable_vm=1 hmos.hdf_pm_test=0123456789abcdef0123456789abcdef "
                 "hmos.hdf_pm_test=0123456789abcdef0123456789abcdef suspend.pm_test_delay=0", nonce));
    assert(!Args("hmos.disposable_vm=1 hmos.hdf_pm_test=0123456789abcdef0123456789abcdef "
                 "suspend.pm_test_delay=0 suspend.pm_test_delay=0", nonce));
    const unsigned char compatible[] = "other,vendor\0linux,dummy-virt\0";
    assert(compatible_valid(compatible, sizeof(compatible) - 1));
    assert(!compatible_valid(compatible, sizeof(compatible) - 2));
    assert(!compatible_valid((const unsigned char *)"linux,dummy-virt-x\0", 19));
    assert(!compatible_valid((const unsigned char *)"", 0));
}

static bool Mode(const char *input, const char *expected)
{
    char bytes[256], selected[16];
    assert(strlen(input) < sizeof(bytes));
    strcpy(bytes, input);
    return selected_test(bytes, selected) && strcmp(selected, expected) == 0;
}

static void Modes(void)
{
    assert(Mode("[none] core processors platform devices freezer\n", "none"));
    assert(Mode("none core processors platform devices [freezer]\n", "freezer"));
    assert(Mode("none core [processors] platform devices freezer\n", "processors"));
    assert(!Mode("none core processors platform devices freezer\n", "none"));
    assert(!Mode("[none] core processors platform devices [freezer]\n", "freezer"));
    assert(!Mode("[none] core processors platform devices unknown\n", "none"));
    assert(!Mode("[none] core processors platform devices freezer freezer\n", "none"));
    assert(!Mode("[none] core processors platform devices\n", "none"));
    assert(!Mode("none core processors platform devices [freezer\n", "freezer"));
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    if (!strcmp(argv[1], "events")) Events();
    else if (!strcmp(argv[1], "ack")) Ack();
    else if (!strcmp(argv[1], "boot")) Boot();
    else if (!strcmp(argv[1], "modes")) Modes();
    else assert(false);
    return 0;
}
'''


class HdfPmParserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shlex.split(os.environ.get('CC', 'cc'))
        if not compiler or shutil.which(compiler[0]) is None:
            raise unittest.SkipTest('Host C compiler unavailable; PM kernel runtime unverified')
        cls.temporary = tempfile.TemporaryDirectory(prefix='hdf-pm-parsers-')
        cls.addClassCleanup(cls.temporary.cleanup)
        tree = Path(cls.temporary.name)
        fixture = struct.pack('<IQQIII', 24, 1, 0x0123456789abcdef, 0, 0, 0)
        harness = tree / 'parsers.c'
        harness.write_text(HARNESS.replace('EVENT_FIXTURE', ', '.join(map(str, fixture))))
        cls.parser = tree / 'parsers'
        cls.invalid_nonce = tree / 'guest-invalid-nonce'
        cls.valid_nonce = tree / 'guest-valid-nonce'
        common = compiler + ['-std=c11', '-Os', '-Wall', '-Wextra', '-Werror']
        builds = [
            common + ['-I' + str(SOURCE.parent), str(harness), '-o', str(cls.parser)],
            common + [str(SOURCE), '-o', str(cls.invalid_nonce)],
            common + ['-DHMOS_VM_NONCE="' + NONCE + '"', str(SOURCE), '-o', str(cls.valid_nonce)],
        ]
        for command in builds:
            result = subprocess.run(command, text=True, capture_output=True, timeout=60)
            if result.returncode:
                raise AssertionError('PM guest parser/guard compile failed:\n' + result.stderr)

    def run_parser(self, mode):
        result = subprocess.run([str(self.parser), mode], text=True,
                                capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_exact_24_byte_object_in_32_byte_raw_sbuf_and_reject_malformed(self):
        self.run_parser('events')

    def test_ack_is_one_raw_u64_without_buffer_or_binder_prefix(self):
        self.assertEqual(self.run_parser('ack').strip(),
                         struct.pack('<Q', 0x0123456789abcdef).hex())

    def test_strict_nonce_bootargs_and_nul_delimited_qemu_compatible(self):
        self.run_parser('boot')

    def test_previous_and_selected_pm_test_parsing(self):
        self.run_parser('modes')

    def assert_refused(self, executable, arguments):
        result = subprocess.run([str(executable), *arguments], text=True,
                                capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.startswith('Refusing: '), result.stderr)

    def test_default_invalid_nonce_refuses_even_explicit_pm_argv(self):
        self.assert_refused(self.invalid_nonce, ['--disposable-pm-freezer-test'])

    def test_valid_nonce_refuses_missing_wrong_and_extra_argv(self):
        for arguments in ([], ['--disposable-test-kernel'],
                          ['--disposable-pm-freezer-test', 'extra']):
            with self.subTest(arguments=arguments):
                self.assert_refused(self.valid_nonce, arguments)


if __name__ == '__main__':
    unittest.main()
