// SPDX-License-Identifier: MIT
/* PID 1 for the disposable QEMU-only native-interface test. Never run on a phone. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <sys/vfs.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef HMOS_VM_NONCE
#define HMOS_VM_NONCE "compile-only-unconfigured"
#endif
#ifndef HMOS_VM_BINDERFS
#define HMOS_VM_BINDERFS 0
#endif
#if HMOS_VM_BINDERFS != 0 && HMOS_VM_BINDERFS != 1
#error "HMOS_VM_BINDERFS must match the selected kernel configuration"
#endif

#define PREFIX "HMOS_NATIVE_VM_V1 "

static _Noreturn void fail(const char *operation)
{
    int error = errno;
    fprintf(stderr, PREFIX "FAIL nonce=%s operation=%s errno=%d\n",
            HMOS_VM_NONCE, operation, error);
    fflush(NULL);
    sync();
    (void)reboot(RB_POWER_OFF);
    for (;;)
        pause();
}

static void mount_fs(const char *source, const char *target,
                     const char *type, unsigned long flags, const char *data)
{
    if (mount(source, target, type, flags, data) != 0)
        fail(target);
}

static void device(const char *path, unsigned int major_number,
                   unsigned int minor_number)
{
    if (mknod(path, S_IFCHR | 0600, makedev(major_number, minor_number)) != 0)
        fail(path);
}

static void class_device(const char *class_name, const char *name, const char *target)
{
    char path[128], extra;
    unsigned int major_number, minor_number;
    FILE *file;
    int converted;

    if (snprintf(path, sizeof(path), "/sys/class/%s/%s/dev", class_name, name)
            >= (int)sizeof(path))
        fail("class-device-name");
    file = fopen(path, "r");
    if (!file)
        fail(path);
    converted = fscanf(file, "%u:%u %c", &major_number, &minor_number, &extra);
    if (fclose(file) != 0)
        fail("close-device-sysfs");
    if (converted != 2 || major_number > 4095 || minor_number > 1048575) {
        errno = EINVAL;
        fail("invalid-device-number");
    }
    device(target, major_number, minor_number);
}

static void binder_device(void)
{
#if HMOS_VM_BINDERFS
    struct stat identity;
    struct statfs filesystem;
    int fd;

    if (mkdir("/dev/binderfs", 0700) != 0)
        fail("mkdir-binderfs");
    mount_fs("binder", "/dev/binderfs", "binder", MS_NOSUID | MS_NOEXEC, NULL);
    /* This ACK creates CONFIG_ANDROID_BINDER_DEVICES when binderfs mounts.
     * Keep its real inode: mknod outside binderfs loses binder's i_private. */
    fd = open("/dev/binderfs/binder", O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        fail("binderfs-open");
    if (fstat(fd, &identity) != 0)
        fail("binderfs-stat");
    if (fstatfs(fd, &filesystem) != 0)
        fail("binderfs-statfs");
    if (!S_ISCHR(identity.st_mode) || filesystem.f_type != BINDERFS_SUPER_MAGIC) {
        errno = ENODEV;
        fail("binderfs-device-identity");
    }
    if (close(fd) != 0)
        fail("binderfs-close");
    if (symlink("binderfs/binder", "/dev/binder") != 0)
        fail("binderfs-alias");
#else
    class_device("misc", "binder", "/dev/binder");
#endif
}

static bool disposable_bootarg(void)
{
    char line[4096], *saved = NULL, *word;
    FILE *file = fopen("/proc/cmdline", "r");
    if (!file)
        return false;
    if (!fgets(line, sizeof(line), file)) {
        fclose(file);
        return false;
    }
    fclose(file);
    for (word = strtok_r(line, " \t\n", &saved); word;
         word = strtok_r(NULL, " \t\n", &saved)) {
        if (!strcmp(word, "hmos.disposable_vm=1"))
            return true;
    }
    return false;
}

static void run_selftest(const char *path, const char *label, unsigned int seconds)
{
    int status;
    pid_t child, waited;

    child = fork();
    if (child < 0)
        fail("fork-selftest");
    if (child == 0) {
        char *const argv[] = {(char *)path, "--disposable-test-kernel", NULL};
        char *const envp[] = {"PATH=/", NULL};
        alarm(seconds);
        execve(path, argv, envp);
        perror("execve-selftest");
        _exit(127);
    }
    do {
        waited = waitpid(child, &status, 0);
    } while (waited < 0 && errno == EINTR);
    if (waited != child)
        fail("waitpid-selftest");
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        fprintf(stderr, PREFIX "CHILD nonce=%s test=%s wait_status=%d\n",
                HMOS_VM_NONCE, label, status);
        errno = ECHILD;
        fail(label);
    }
    printf(PREFIX "%s_CHILD_PASS nonce=%s child_exit=0\n", label, HMOS_VM_NONCE);
}

int main(void)
{
    struct utsname machine;
    char marker[128], compatible[512];
    const char expected[] = HMOS_VM_NONCE "\n";
    FILE *file;
    size_t length;
    int console, enforcing;

    /* These checks precede mounts or mknod. A normal host invocation refuses. */
    if (getpid() != 1 || uname(&machine) != 0 || strcmp(machine.machine, "aarch64")) {
        fputs("Refusing: disposable ARM64 initramfs PID 1 only\n", stderr);
        return 2;
    }
    file = fopen("/hmos-vm-only", "r");
    if (!file || !fgets(marker, sizeof(marker), file) || strcmp(marker, expected)) {
        fputs("Refusing: missing disposable initramfs marker\n", stderr);
        if (file)
            fclose(file);
        return 2;
    }
    fclose(file);
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);
    mount_fs("proc", "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL);
    if (!disposable_bootarg()) {
        errno = EPERM;
        fail("missing-disposable-bootarg");
    }
    mount_fs("sysfs", "/sys", "sysfs", MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL);
    file = fopen("/sys/firmware/devicetree/base/compatible", "r");
    if (!file)
        fail("missing-virt-compatible");
    length = fread(compatible, 1, sizeof(compatible), file);
    fclose(file);
    if (!memmem(compatible, length, "linux,dummy-virt", strlen("linux,dummy-virt"))) {
        errno = ENODEV;
        fail("not-qemu-virt");
    }
    mount_fs("tmpfs", "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "mode=0755,size=4m");
    device("/dev/console", 5, 1);
    device("/dev/null", 1, 3);
    console = open("/dev/console", O_RDWR | O_NOCTTY);
    if (console < 0)
        fail("console-open");
    for (int descriptor = 0; descriptor < 3; ++descriptor) {
        if (dup2(console, descriptor) < 0)
            fail("console-dup");
    }
    if (console > 2)
        close(console);
    mount_fs("tmpfs", "/tmp", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
             "mode=1777,size=4m");

    /* GKI disables SELINUX_BOOTPARAM; enforcing=0 uses its DEVELOP option.
     * This VM deliberately loads no policy and proves no SELinux enforcement. */
    mount_fs("selinuxfs", "/sys/fs/selinux", "selinuxfs",
             MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL);
    file = fopen("/sys/fs/selinux/enforce", "r");
    if (!file)
        fail("selinux-enforce-open");
    if (fscanf(file, "%d", &enforcing) != 1 || enforcing != 0) {
        fclose(file);
        errno = EPERM;
        fail("vm-requires-permissive-selinux");
    }
    fclose(file);
    class_device("misc", "access_token_id", "/dev/access_token_id");
    binder_device();
    if (mkdir("/dev/hdf", 0750) != 0)
        fail("mkdir-hdf");
    class_device("hdf", "dev_mgr", "/dev/hdf/dev_mgr");
    class_device("hdf", "hdf_kevent", "/dev/hdf/hdf_kevent");
    printf(PREFIX "START nonce=%s machine=aarch64 policy=permissive-vm-only\n",
           HMOS_VM_NONCE);
    run_selftest("/access-token-selftest", "TOKEN", 90);
    run_selftest("/hdf-selftest", "HDF", 30);
    printf(PREFIX "PASS nonce=%s child_exit=0 machine=aarch64 policy=permissive-vm-only\n",
           HMOS_VM_NONCE);
    printf(PREFIX "POWEROFF nonce=%s\n", HMOS_VM_NONCE);
    fflush(NULL);
    sync();
    if (reboot(RB_POWER_OFF) != 0)
        fail("poweroff-returned-error");
    errno = EIO;
    fail("poweroff-returned");
}
