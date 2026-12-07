# SPDX-License-Identifier: MIT
"""Compile the real guest Binder selector with explicit host syscall fixtures."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tests/native/vm-init.c'


class VmBinderDeviceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiler = shutil.which('cc') or shutil.which('clang') or shutil.which('gcc')
        if not cls.compiler:
            raise unittest.SkipTest('Host C compiler unavailable')
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        text = SOURCE.read_text()
        function = 'static void binder_device(void)\n' + text.split(
            'static void binder_device(void)\n', 1)[1].split(
                '\nstatic bool disposable_bootarg', 1)[0]
        fixture = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/vfs.h>

static int stage;
#if HMOS_VM_BINDERFS
static int failure_case;
static jmp_buf escape;
static const char *failure_operation;
static _Noreturn void fail(const char *operation)
{
    failure_operation = operation;
    longjmp(escape, 1);
}
static int fake_mkdir(const char *path, mode_t mode)
{
    assert(++stage == 1 && !strcmp(path, "/dev/binderfs") && mode == 0700);
    return failure_case == 1 ? -1 : 0;
}
static void mount_fs(const char *source, const char *target, const char *type,
                     unsigned long flags, const char *data)
{
    assert(++stage == 2 && !strcmp(source, "binder") && !strcmp(type, "binder"));
    assert(!strcmp(target, "/dev/binderfs") && data == NULL);
    assert(flags == (MS_NOSUID | MS_NOEXEC) && !(flags & MS_NODEV));
    if (failure_case == 2)
        fail("mount-binderfs");
}
static int fake_open(const char *path, int flags)
{
    assert(++stage == 3 && !strcmp(path, "/dev/binderfs/binder"));
    assert(flags == (O_RDWR | O_CLOEXEC | O_NOFOLLOW));
    return failure_case == 3 ? -1 : 42;
}
static int fake_fstat(int fd, struct stat *identity)
{
    assert(++stage == 4 && fd == 42);
    identity->st_mode = failure_case == 6 ? S_IFREG | 0600 : S_IFCHR | 0600;
    return failure_case == 4 ? -1 : 0;
}
static int fake_fstatfs(int fd, struct statfs *filesystem)
{
    assert(++stage == 5 && fd == 42);
    filesystem->f_type = failure_case == 7 ? 0 : BINDERFS_SUPER_MAGIC;
    return failure_case == 5 ? -1 : 0;
}
static int fake_close(int fd)
{
    assert(++stage == 6 && fd == 42);
    return failure_case == 8 ? -1 : 0;
}
static int fake_symlink(const char *source, const char *target)
{
    assert(++stage == 7 && !strcmp(source, "binderfs/binder"));
    assert(!strcmp(target, "/dev/binder"));
    return failure_case == 9 ? -1 : 0;
}
#define mkdir fake_mkdir
#define open fake_open
#define fstat fake_fstat
#define fstatfs fake_fstatfs
#define close fake_close
#define symlink fake_symlink
#else
static void class_device(const char *class_name, const char *name, const char *target)
{
    assert(++stage == 1 && !strcmp(class_name, "misc") && !strcmp(name, "binder"));
    assert(!strcmp(target, "/dev/binder"));
}
#endif
'''
        main = r'''
int main(int argc, char **argv)
{
#if HMOS_VM_BINDERFS
    static const char *const operations[] = {
        "", "mkdir-binderfs", "mount-binderfs", "binderfs-open", "binderfs-stat",
        "binderfs-statfs", "binderfs-device-identity", "binderfs-device-identity",
        "binderfs-close", "binderfs-alias"
    };
    static const int stages[] = {7, 1, 2, 3, 4, 5, 5, 5, 6, 7};
    failure_case = argc == 2 ? atoi(argv[1]) : 0;
    assert(failure_case >= 0 && failure_case <= 9);
    if (setjmp(escape) == 0) {
        binder_device();
        assert(failure_case == 0);
    } else {
        assert(failure_case != 0);
        assert(!strcmp(failure_operation, operations[failure_case]));
        if (failure_case == 6 || failure_case == 7)
            assert(errno == ENODEV);
    }
    assert(stage == stages[failure_case]);
#else
    (void)argc;
    (void)argv;
    binder_device();
    assert(stage == 1);
#endif
    puts("PASS: actual guest Binder selector under host syscall fixtures");
    return 0;
}
'''
        path = cls.root / 'selector.c'
        path.write_text(fixture + function + main)
        cls.executables = {}
        for mode in (0, 1):
            output = cls.root / ('binder-' + str(mode))
            subprocess.run([cls.compiler, '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
                            '-DHMOS_VM_BINDERFS=' + str(mode), str(path), '-o', str(output)],
                           check=True, capture_output=True, timeout=30)
            cls.executables[mode] = output

    def run_fixture(self, mode, case=0):
        result = subprocess.run([str(self.executables[mode]), str(case)], check=True,
                                text=True, capture_output=True, timeout=5)
        self.assertIn('PASS: actual guest Binder selector', result.stdout)

    def test_misc_route_uses_published_class_device(self):
        self.run_fixture(0)

    def test_binderfs_route_mounts_and_preserves_real_device_inode(self):
        self.run_fixture(1)

    def test_binderfs_failures_stop_before_publishing_an_alias(self):
        for case in range(1, 10):
            with self.subTest(case=case):
                self.run_fixture(1, case)

    def test_complete_guest_compiles_in_both_configuration_modes_without_running(self):
        for mode in (0, 1):
            with self.subTest(mode=mode):
                subprocess.run([self.compiler, '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
                                '-DHMOS_VM_BINDERFS=' + str(mode), '-c', str(SOURCE),
                                '-o', str(self.root / ('init-' + str(mode) + '.o'))],
                               check=True, capture_output=True, timeout=30)


if __name__ == '__main__':
    unittest.main()
