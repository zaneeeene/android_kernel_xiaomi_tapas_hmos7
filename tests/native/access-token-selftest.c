// SPDX-License-Identifier: MIT
/* Run only inside a disposable kernel test image built with this patch.
 * This exercises real ioctls, identity mutation in this process and permission
 * cache mutation. It is not an ordinary unprivileged host test or device probe.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <linux/access_tokenid.h>
#include <linux/android/binder.h>

#define CHECK(x) do { if (!(x)) { \
    fprintf(stderr, "FAIL line %d: %s (errno=%d)\n", __LINE__, #x, errno); \
    exit(1); } } while (0)

static void drop_to(uid_t uid)
{
    CHECK(setgroups(0, NULL) == 0);
    CHECK(setgid(uid) == 0);
    CHECK(setuid(uid) == 0);
}

static void expect_child(pid_t child)
{
    int status;
    CHECK(child > 0);
    CHECK(waitpid(child, &status, 0) == child);
    CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 0);
}

static void test_cache(int fd)
{
    ioctl_add_perm_data first = {.token = 0x5ade1201};
    ioctl_add_perm_data second = {.token = 0x5ade1202};
    ioctl_set_get_perm_data request = {.token = first.token, .op_code = 2047};

    errno = 0;
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_PERMISSION, &request) == -1 && errno == ENODATA);
    CHECK(ioctl(fd, ACCESS_TOKENID_ADD_PERMISSIONS, &first) == 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_ADD_PERMISSIONS, &second) == 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_PERMISSION, &request) == 0);
    request.is_granted = 1;
    CHECK(ioctl(fd, ACCESS_TOKENID_SET_PERMISSION, &request) == 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_PERMISSION, &request) == 1);
    request.op_code = 2048;
    errno = 0;
    CHECK(ioctl(fd, ACCESS_TOKENID_SET_PERMISSION, &request) == -1 && errno == EINVAL);
    request.op_code = 2047;
    CHECK(ioctl(fd, ACCESS_TOKENID_REMOVE_PERMISSIONS, &first.token) == 0);
    errno = 0;
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_PERMISSION, &request) == -1 && errno == ENODATA);
    request.token = second.token;
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_PERMISSION, &request) == 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_REMOVE_PERMISSIONS, &second.token) == 0);
}

int main(int argc, char **argv)
{
    uint64_t old_token, old_ftoken, token = 0x1122334455667788ULL;
    uint64_t ftoken = 0x8877665544332211ULL, got;
    ioctl_add_perm_data denied = {.token = 0x5ade1200};
    struct binder_feature_set features = {0};
    pid_t child;
    int fd, binder;

    if (argc != 2 || strcmp(argv[1], "--disposable-test-kernel")) {
        fputs("Run only in a disposable patched kernel with --disposable-test-kernel\n", stderr);
        return 2;
    }
    CHECK(getuid() == 0);
    fd = open("/dev/access_token_id", O_RDWR | O_CLOEXEC);
    CHECK(fd >= 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_TOKENID, &old_token) == 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_FTOKENID, &old_ftoken) == 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_SET_TOKENID, &token) == 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_SET_FTOKENID, &ftoken) == 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_TOKENID, &got) == 0 && got == token);
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_FTOKENID, &got) == 0 && got == ftoken);
    errno = 0;
    CHECK(ioctl(fd, ACCESS_TOKENID_ADD_PERMISSIONS, &denied) == -1 && errno == EPERM);
    errno = 0;
    CHECK(ioctl(fd, _IOR('A', GET_TOKEN_ID, uint32_t), &got) == -1 && errno == ENOTTY);
    child = fork();
    CHECK(child >= 0);
    if (!child) {
        CHECK(ioctl(fd, ACCESS_TOKENID_GET_TOKENID, &got) == 0 && got == token);
        CHECK(ioctl(fd, ACCESS_TOKENID_GET_FTOKENID, &got) == 0 && got == 0);
        _exit(0);
    }
    expect_child(child);
    child = fork();
    CHECK(child >= 0);
    if (!child) {
        drop_to(65534);
        errno = 0;
        CHECK(ioctl(fd, ACCESS_TOKENID_SET_TOKENID, &token) == -1 && errno == EPERM);
        errno = 0;
        CHECK(ioctl(fd, ACCESS_TOKENID_SET_FTOKENID, &ftoken) == -1 && errno == EPERM);
        errno = 0;
        CHECK(ioctl(fd, ACCESS_TOKENID_ADD_PERMISSIONS, &denied) == -1 && errno == EPERM);
        _exit(0);
    }
    expect_child(child);
    child = fork();
    CHECK(child >= 0);
    if (!child) {
        drop_to(3020);
        test_cache(fd);
        _exit(0);
    }
    expect_child(child);
    CHECK(ioctl(fd, ACCESS_TOKENID_SET_TOKENID, &old_token) == 0);
    CHECK(ioctl(fd, ACCESS_TOKENID_SET_FTOKENID, &old_ftoken) == 0);
    close(fd);
    binder = open("/dev/binder", O_RDWR | O_CLOEXEC);
    CHECK(binder >= 0);
    CHECK(ioctl(binder, BINDER_FEATURE_SET, &features) == 0);
    CHECK((features.feature_set & 5) == 5);
    close(binder);
    puts("PASS: token values, fork inheritance/reset, denied mutation, real permission bitmap, Binder features");
    puts("Not tested here: Binder cross-process/nested/one-way identity propagation or HarmonyOS7 ABI");
    return 0;
}
