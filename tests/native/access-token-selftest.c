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

static void test_binder_extensions(int binder)
{
    struct access_token tokens;
    struct binder_sender_info sender;
    const uint64_t canary = 0xcafe01234567deadULL;
    struct {
        struct access_token_legacy value;
        uint64_t guard;
    } legacy_tokens = {.guard = canary};
    struct {
        struct binder_sender_info_legacy value;
        uint64_t guard;
    } legacy_sender = {.guard = canary};

    /* No transaction has been received on this Binder thread: identity is zero.
     * Poison output so zero reserved fields must be supplied by the kernel.
     */
    memset(&tokens, 0xa5, sizeof(tokens));
    CHECK(ioctl(binder, BINDER_GET_ACCESS_TOKEN, &tokens) == 0);
    CHECK(tokens.sender_tokenid == 0 && tokens.first_tokenid == 0);
    CHECK(tokens.reserved[0] == 0 && tokens.reserved[1] == 0);
    CHECK(ioctl(binder, BINDER_GET_ACCESS_TOKEN_LEGACY, &legacy_tokens.value) == 0);
    CHECK(legacy_tokens.value.sender_tokenid == tokens.sender_tokenid);
    CHECK(legacy_tokens.value.first_tokenid == tokens.first_tokenid);
    CHECK(legacy_tokens.guard == canary);

    memset(&sender, 0xa5, sizeof(sender));
    CHECK(ioctl(binder, BINDER_GET_SENDER_INFO, &sender) == 0);
    CHECK(sender.tokens.sender_tokenid == 0 && sender.tokens.first_tokenid == 0);
    CHECK(sender.tokens.reserved[0] == 0 && sender.tokens.reserved[1] == 0);
    CHECK(sender.sender_pid_nr == 0);
    CHECK(ioctl(binder, BINDER_GET_SENDER_INFO_LEGACY, &legacy_sender.value) == 0);
    CHECK(legacy_sender.value.tokens.sender_tokenid == sender.tokens.sender_tokenid);
    CHECK(legacy_sender.value.tokens.first_tokenid == sender.tokens.first_tokenid);
    CHECK(legacy_sender.value.sender_pid_nr == sender.sender_pid_nr);
    CHECK(legacy_sender.guard == canary);
}

int main(int argc, char **argv)
{
    uint64_t old_token, old_ftoken, token = 0x1122334455667788ULL;
    uint64_t ftoken = 0x8877665544332211ULL, got;
    ioctl_add_perm_data denied = {.token = 0x5ade1200};
    struct binder_feature_set features = {0};
    uint32_t spm_version = 0x5a5a5a5a;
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
    errno = 0;
    CHECK(ioctl(fd, ACCESS_TOKENID_GET_SPM_VERSION, &spm_version) == -1 &&
          errno == EOPNOTSUPP);
    CHECK(spm_version == 0x5a5a5a5a);
    errno = 0;
    CHECK(ioctl(fd, _IOR('A', 25, uint64_t), &got) == -1 && errno == ENOTTY);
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
    test_binder_extensions(binder);
    close(binder);
    puts("PASS: token values, fork inheritance/reset, denied mutation, real permission bitmap, Binder features");
    puts("PASS: donor 32/40-byte and legacy 16/24-byte Binder replies, reserved zeros, honest SPM unsupported");
    puts("Not tested here: Binder cross-process/nested/one-way identity propagation or full HarmonyOS7 ABI");
    return 0;
}
