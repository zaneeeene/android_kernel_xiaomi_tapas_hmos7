// SPDX-License-Identifier: MIT
/* INACTIVE CANDIDATE: real HDF PM notifier, disposable QEMU guest ONLY.
 * Requires a dedicated PID 1/nonce/boot configuration; never run on a phone.
 * main.c/suspend.c/process.c at ACK ff4a6c3 plus actual patch-0003 HDF
 * establish the contracts explained and hashed in docs/hdf-pm-test.md.
 * No mock event producer, kernel-address dereference, duplicate ack or poweroff.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <sys/vfs.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#ifndef HMOS_VM_NONCE
#define HMOS_VM_NONCE "compile-only-unconfigured"
#endif

#define HDF_WRITE_READ _IO('b', 1)
#define HDF_READ_DEV_EVENT _IO('b', 2)
#define HDF_LISTEN_EVENT_START _IO('b', 3)
#define HDF_LISTEN_EVENT_STOP _IO('b', 4)
#define HDF_EVENT_NODATA 207 /* -HDF_DEV_ERR_NODATA, not a POSIX-name guess. */
#define HDF_EVENT_NORANGE 208 /* -HDF_DEV_ERR_NORANGE. */
#define HDF_SYSEVENT 0xfade
#define PM_EVENT_BYTES 32U
#define SYSFS_MAGIC_VALUE 0x62656572L
#define CANARY UINT64_C(0xe7b3046c291d8fa0)

/* Same size-less ioctl and AArch64 wire layout as hdf-selftest.c. */
struct hdf_write_read {
    uint32_t write_size;
    uint32_t write_consumed;
    uint64_t write_buffer;
    uint32_t read_size;
    uint32_t read_consumed;
    uint64_t read_buffer;
    int32_t command;
};

struct hdf_sys_event {
    uint64_t event_class;
    uint64_t sync_token;
    uint32_t event_id;
    uint32_t reserved;
};

_Static_assert(sizeof(struct hdf_write_read) == 40, "AArch64 descriptor size");
_Static_assert(_Alignof(struct hdf_write_read) == 8, "descriptor alignment");
_Static_assert(offsetof(struct hdf_write_read, write_buffer) == 8, "write pointer");
_Static_assert(offsetof(struct hdf_write_read, read_size) == 16, "read size");
_Static_assert(offsetof(struct hdf_write_read, read_buffer) == 24, "read pointer");
_Static_assert(offsetof(struct hdf_write_read, command) == 32, "command");
_Static_assert(sizeof(struct hdf_sys_event) == 24, "HdfSysEvent object size");
_Static_assert(offsetof(struct hdf_sys_event, sync_token) == 8, "opaque token");
_Static_assert(offsetof(struct hdf_sys_event, event_id) == 16, "event ID");
_Static_assert(offsetof(struct hdf_sys_event, reserved) == 20, "reserved zero");
_Static_assert(HDF_WRITE_READ == 0x6201 && HDF_READ_DEV_EVENT == 0x6202,
               "legacy ioctl wire numbers");
_Static_assert(HDF_LISTEN_EVENT_START == 0x6203 && HDF_LISTEN_EVENT_STOP == 0x6204,
               "listener wire numbers");

struct event_buffer {
    uint64_t before;
    unsigned char bytes[64];
    uint64_t after;
};

struct state_result {
    int64_t written;
    int32_t error;
    uint32_t reserved;
};

static volatile sig_atomic_t interrupted;

static void signal_stop(int number)
{
    (void)number;
    interrupted = 1;
}

static int64_t milliseconds(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static bool within_deadline(int64_t started, int64_t duration)
{
    int64_t now = milliseconds();
    return now >= started && now - started < duration;
}

static bool nonce_valid(const char *nonce)
{
    return strlen(nonce) == 32 && strspn(nonce, "0123456789abcdef") == 32;
}

/* Pure parsers are also compiled by the host parser-only tests. */
static bool bootargs_valid(char *line, const char *nonce)
{
    unsigned int disposable = 0, pm_nonce = 0, delay = 0;
    char expected[64], *saved = NULL, *word;
    if (!nonce_valid(nonce) || snprintf(expected, sizeof(expected),
            "hmos.hdf_pm_test=%s", nonce) >= (int)sizeof(expected))
        return false;
    for (word = strtok_r(line, " \t\r\n", &saved); word;
         word = strtok_r(NULL, " \t\r\n", &saved)) {
        if (strncmp(word, "hmos.disposable_vm=", 19) == 0) {
            if (strcmp(word, "hmos.disposable_vm=1") != 0 || ++disposable != 1)
                return false;
        } else if (strncmp(word, "hmos.hdf_pm_test=", 17) == 0) {
            if (strcmp(word, expected) != 0 || ++pm_nonce != 1)
                return false;
        } else if (strncmp(word, "suspend.pm_test_delay=", 22) == 0) {
            if (strcmp(word, "suspend.pm_test_delay=0") != 0 || ++delay != 1)
                return false;
        }
    }
    return disposable == 1 && pm_nonce == 1 && delay == 1;
}

static bool compatible_valid(const unsigned char *bytes, size_t length)
{
    bool found = false;
    for (size_t at = 0; at < length;) {
        const unsigned char *end = memchr(bytes + at, 0, length - at);
        if (end == NULL)
            return false;
        if (strcmp((const char *)bytes + at, "linux,dummy-virt") == 0)
            found = true;
        at = (size_t)(end - bytes) + 1;
    }
    return found;
}

static bool selected_test(char *line, char selected[16])
{
    const char *const names[] = {"none", "core", "processors", "platform", "devices", "freezer"};
    unsigned int seen = 0, chosen = 0;
    char *saved = NULL, *word;
    selected[0] = '\0';
    for (word = strtok_r(line, " \t\r\n", &saved); word;
         word = strtok_r(NULL, " \t\r\n", &saved)) {
        size_t length = strlen(word);
        bool active = length >= 2 && word[0] == '[' && word[length - 1] == ']';
        size_t index;
        if (active) {
            word[--length] = '\0';
            ++word;
        }
        for (index = 0; index < sizeof(names) / sizeof(names[0]); ++index)
            if (strcmp(word, names[index]) == 0)
                break;
        if (index == sizeof(names) / sizeof(names[0]) || (seen & (1U << index)))
            return false;
        seen |= 1U << index;
        if (active) {
            if (++chosen != 1)
                return false;
            strcpy(selected, word);
        }
    }
    return chosen == 1 && seen == 0x3f;
}

static bool decode_pm_event(const unsigned char *bytes, size_t length,
                            uint32_t expected_id, uint64_t *token)
{
    uint32_t object_length, content_length;
    struct hdf_sys_event event;
    if (length != PM_EVENT_BYTES || (expected_id != 0 && expected_id != 2))
        return false;
    memcpy(&object_length, bytes, sizeof(object_length));
    memcpy(&event, bytes + 4, sizeof(event)); /* Raw SBuf alignment is four. */
    memcpy(&content_length, bytes + 28, sizeof(content_length));
    if (object_length != sizeof(event) || event.event_class != 1 ||
        event.event_id != expected_id || event.reserved != 0 || content_length != 0 ||
        (expected_id == 0 ? event.sync_token == 0 : event.sync_token != 0))
        return false;
    *token = event.sync_token; /* Opaque: never dereferenced or printed. */
    return true;
}

static void serialize_ack(uint64_t token, unsigned char bytes[8])
{
    memcpy(bytes, &token, sizeof(token)); /* HdfSbufWriteUint64: no buffer-length prefix. */
}

static ssize_t read_fd(int fd, unsigned char *bytes, size_t capacity)
{
    ssize_t length;
    if (lseek(fd, 0, SEEK_SET) != 0)
        return -1;
    length = read(fd, bytes, capacity - 1);
    if (length < 0 || (size_t)length >= capacity - 1)
        return -1;
    bytes[length] = 0;
    return length;
}

static ssize_t read_path(const char *path, unsigned char *bytes, size_t capacity)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    ssize_t length;
    if (fd < 0)
        return -1;
    length = read_fd(fd, bytes, capacity);
    if (close(fd) != 0)
        return -1;
    return length;
}

static bool require_disposable_vm(int argc, char **argv)
{
    struct utsname machine;
    struct stat marker;
    unsigned char bytes[4096];
    const uint16_t endian = 1;
    ssize_t length;
    /* All admission checks, including both nonces, precede ANY power write. */
    if (argc != 2 || strcmp(argv[1], "--disposable-pm-freezer-test") != 0 ||
        !nonce_valid(HMOS_VM_NONCE) || getuid() != 0 || geteuid() != 0 ||
        getpid() <= 1 || getppid() != 1 || uname(&machine) != 0 ||
        strcmp(machine.machine, "aarch64") != 0 || *(const unsigned char *)&endian != 1)
        return false;
    if (lstat("/hmos-vm-only", &marker) != 0 || !S_ISREG(marker.st_mode) ||
        marker.st_uid != 0 || marker.st_nlink != 1 || (marker.st_mode & 022) || marker.st_size != 33)
        return false;
    length = read_path("/hmos-vm-only", bytes, sizeof(bytes));
    if (length != 33 || bytes[32] != '\n')
        return false;
    /* Compare terminated strings: the default invalid nonce is shorter than
     * 32 bytes and must still compile safely before its early refusal. */
    bytes[32] = '\0';
    if (strcmp((const char *)bytes, HMOS_VM_NONCE) != 0)
        return false;
    length = read_path("/proc/cmdline", bytes, sizeof(bytes));
    if (length <= 0 || !bootargs_valid((char *)bytes, HMOS_VM_NONCE))
        return false;
    length = read_path("/sys/firmware/devicetree/base/compatible", bytes, sizeof(bytes));
    return length > 0 && compatible_valid(bytes, (size_t)length);
}

static int sysfs_open(const char *path, int flags)
{
    struct statfs filesystem;
    struct stat status;
    int fd = open(path, flags | O_CLOEXEC | O_NOFOLLOW);
    if (fd >= 0 && (fstatfs(fd, &filesystem) != 0 ||
            filesystem.f_type != SYSFS_MAGIC_VALUE || fstat(fd, &status) != 0 ||
            !S_ISREG(status.st_mode) || status.st_uid != 0)) {
        close(fd);
        fd = -1;
    }
    return fd;
}

static bool write_test_mode(int fd, const char *mode)
{
    char value[20];
    int length = snprintf(value, sizeof(value), "%s\n", mode);
    return length > 0 && length < (int)sizeof(value) && lseek(fd, 0, SEEK_SET) == 0 &&
           write(fd, value, (size_t)length) == length;
}

static bool test_mode_is(int fd, const char *expected)
{
    unsigned char bytes[256];
    char mode[16];
    return read_fd(fd, bytes, sizeof(bytes)) > 0 && selected_test((char *)bytes, mode) &&
           strcmp(mode, expected) == 0;
}

static int open_event_node(void)
{
    struct stat identity;
    unsigned char bytes[64];
    unsigned int major_number, minor_number;
    char extra;
    int fd;
    if (read_path("/sys/class/hdf/hdf_kevent/dev", bytes, sizeof(bytes)) <= 0 ||
        sscanf((char *)bytes, "%u:%u %c", &major_number, &minor_number, &extra) != 2 ||
        major_number > 4095 || minor_number > 1048575)
        return -1;
    fd = open("/dev/hdf/hdf_kevent", O_RDWR | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (fd >= 0 && (fstat(fd, &identity) != 0 || !S_ISCHR(identity.st_mode) ||
        major(identity.st_rdev) != major_number || minor(identity.st_rdev) != minor_number)) {
        close(fd);
        fd = -1;
    }
    return fd;
}

static int event_poll(int fd, int64_t deadline)
{
    struct pollfd descriptor = {.fd = fd, .events = POLLIN};
    int result;
    do {
        int64_t now = milliseconds(), left = deadline - now;
        if (now < 0 || interrupted)
            return -1;
        result = poll(&descriptor, 1, left > 0 ? (int)left : 0);
    } while (result < 0 && errno == EINTR);
    if (result == 0)
        return 0;
    return result == 1 && descriptor.revents == POLLIN ? 1 : -1;
}

static void poison(struct event_buffer *buffer)
{
    buffer->before = CANARY;
    buffer->after = CANARY;
    memset(buffer->bytes, 0xa5, sizeof(buffer->bytes));
}

static bool intact(const struct event_buffer *buffer, size_t from)
{
    if (buffer->before != CANARY || buffer->after != CANARY)
        return false;
    for (size_t at = from; at < sizeof(buffer->bytes); ++at)
        if (buffer->bytes[at] != 0xa5)
            return false;
    return true;
}

static bool event_empty(int fd)
{
    struct event_buffer buffer;
    struct hdf_write_read wire = {.read_size = sizeof(buffer.bytes),
        .read_buffer = (uintptr_t)buffer.bytes, .command = -123};
    struct hdf_write_read original;
    memcpy(&original, &wire, sizeof(wire));
    poison(&buffer);
    errno = 0;
    return event_poll(fd, milliseconds()) == 0 &&
           ioctl(fd, HDF_READ_DEV_EVENT, &wire) == -1 && errno == HDF_EVENT_NODATA &&
           memcmp(&wire, &original, sizeof(wire)) == 0 && intact(&buffer, 0);
}

static bool read_event(int fd, uint32_t id, bool resize, uint64_t *token)
{
    struct event_buffer buffer;
    struct hdf_write_read wire = {.read_size = resize ? 1 : PM_EVENT_BYTES,
        .read_buffer = (uintptr_t)buffer.bytes, .command = -123};
    poison(&buffer);
    if (resize) {
        struct hdf_write_read expected;
        memcpy(&expected, &wire, sizeof(wire));
        expected.read_size = PM_EVENT_BYTES;
        errno = 0;
        if (ioctl(fd, HDF_READ_DEV_EVENT, &wire) != -1 || errno != HDF_EVENT_NORANGE ||
            memcmp(&wire, &expected, sizeof(wire)) != 0 || !intact(&buffer, 0) ||
            event_poll(fd, milliseconds()) != 1)
            return false;
    }
    if (ioctl(fd, HDF_READ_DEV_EVENT, &wire) != 0 || wire.read_size != PM_EVENT_BYTES ||
        wire.read_consumed != PM_EVENT_BYTES || wire.command != HDF_SYSEVENT ||
        wire.write_size != 0 || wire.write_consumed != 0 || wire.write_buffer != 0 ||
        wire.read_buffer != (uintptr_t)buffer.bytes || !intact(&buffer, PM_EVENT_BYTES))
        return false;
    return decode_pm_event(buffer.bytes, wire.read_consumed, id, token);
}

static bool acknowledge_once(int fd, uint64_t token)
{
    unsigned char input[8];
    struct event_buffer reply;
    struct hdf_write_read wire = {.write_size = sizeof(input),
        .write_buffer = (uintptr_t)input, .read_size = sizeof(reply.bytes),
        .read_buffer = (uintptr_t)reply.bytes, .command = 1};
    serialize_ack(token, input);
    poison(&reply);
    return ioctl(fd, HDF_WRITE_READ, &wire) == 0 && wire.write_consumed == 0 &&
           wire.read_consumed == 0 && intact(&reply, 0);
}

static bool reap_until(pid_t child, int *status, int64_t deadline)
{
    for (;;) {
        pid_t result = waitpid(child, status, WNOHANG);
        int64_t now;
        if (result == child)
            return true;
        if (result < 0 && errno != EINTR)
            return false;
        now = milliseconds();
        if (now < 0 || now >= deadline)
            return false;
        (void)poll(NULL, 0, 20);
    }
}

static void state_writer(int state_fd, int pm_fd, int event_fd, int report_fd)
{
    struct state_result result = {.written = -1};
    struct sigaction action = {.sa_handler = SIG_DFL};
    (void)sigemptyset(&action.sa_mask);
    (void)sigaction(SIGALRM, &action, NULL);
    (void)sigaction(SIGINT, &action, NULL);
    (void)sigaction(SIGTERM, &action, NULL);
    alarm(30);
    /* Closing this inherited description creates no second HDF client/ack. */
    close(event_fd);
    if (test_mode_is(pm_fd, "freezer")) {
        errno = 0;
        result.written = write(state_fd, "freeze\n", 7); /* Sole state trigger. */
        result.error = result.written == 7 ? 0 : errno;
    } else {
        result.error = EINVAL;
    }
    close(state_fd);
    close(pm_fd);
    if (write(report_fd, &result, sizeof(result)) != (ssize_t)sizeof(result))
        _exit(3);
    close(report_fd);
    _exit(result.written == 7 && result.error == 0 ? 0 : 1);
}

int main(int argc, char **argv)
{
    int pm_fd = -1, state_fd = -1, event_fd = -1, reports[2] = {-1, -1}, status = 0;
    pid_t child = -1;
    bool restore_needed = false, listening = false, passed = false;
    unsigned char bytes[256];
    char previous[16] = {0};
    uint64_t token = 0;
    int64_t started = -1;
    struct state_result result;
    struct sigaction action = {.sa_handler = signal_stop};
    const char *failure = "setup";

    if (!require_disposable_vm(argc, argv)) {
        fputs("Refusing: explicitly admitted nonce-bound disposable QEMU PM guest only\n", stderr);
        return 2;
    }
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);
    (void)sigemptyset(&action.sa_mask);
#define REQUIRE(condition, label) do { if (!(condition)) { failure = label; goto cleanup; } } while (0)
    REQUIRE(sigaction(SIGALRM, &action, NULL) == 0 &&
            sigaction(SIGINT, &action, NULL) == 0 && sigaction(SIGTERM, &action, NULL) == 0,
            "signal handlers");
    alarm(40);
    /* Read-only prerequisites; do not change delay, freezer limits or autosleep. */
    REQUIRE(read_path("/sys/module/suspend/parameters/pm_test_delay", bytes, sizeof(bytes)) == 2 &&
            memcmp(bytes, "0\n", 2) == 0, "verified zero pm_test_delay");
    REQUIRE(read_path("/sys/power/freeze_filesystems", bytes, sizeof(bytes)) == 2 &&
            memcmp(bytes, "0\n", 2) == 0, "filesystem freezing disabled");
    REQUIRE(read_path("/sys/power/pm_freeze_timeout", bytes, sizeof(bytes)) == 6 &&
            memcmp(bytes, "20000\n", 6) == 0, "default bounded freezer timeout");
    REQUIRE(read_path("/sys/power/state", bytes, sizeof(bytes)) > 0 &&
            strstr((char *)bytes, "freeze") != NULL, "freeze state published");
    pm_fd = sysfs_open("/sys/power/pm_test", O_RDWR);
    REQUIRE(pm_fd >= 0 && read_fd(pm_fd, bytes, sizeof(bytes)) > 0 &&
            selected_test((char *)bytes, previous), "read previous pm_test mode");
    state_fd = sysfs_open("/sys/power/state", O_WRONLY);
    event_fd = open_event_node();
    REQUIRE(state_fd >= 0 && event_fd >= 0, "published guest endpoints");
    REQUIRE(ioctl(event_fd, HDF_LISTEN_EVENT_START, 0UL) == 0, "start one listener");
    listening = true;
    REQUIRE(event_empty(event_fd), "initial empty queue");
    REQUIRE(pipe2(reports, O_CLOEXEC) == 0, "child report pipe");
    restore_needed = true; /* Also restore after an uncertain/short pm_test write. */
    REQUIRE(write_test_mode(pm_fd, "freezer") && test_mode_is(pm_fd, "freezer"),
            "select and verify TEST_FREEZER");
    started = milliseconds();
    REQUIRE(started >= 0 && !interrupted, "start deadline");
    child = fork();
    REQUIRE(child >= 0, "fork bounded state writer");
    if (child == 0) {
        close(reports[0]);
        state_writer(state_fd, pm_fd, event_fd, reports[1]);
    }
    close(reports[1]);
    reports[1] = -1;
    close(state_fd);
    state_fd = -1;
    REQUIRE(event_poll(event_fd, started + 2000) == 1 &&
            read_event(event_fd, 0, true, &token), "queued suspend resize/retry/raw object");
    REQUIRE(within_deadline(started, 3000) && event_empty(event_fd), "single consumed suspend");
    REQUIRE(acknowledge_once(event_fd, token), "one real opaque-token acknowledgement");
    token = 0;
    REQUIRE(event_poll(event_fd, started + 4000) == 1 &&
            read_event(event_fd, 2, false, &token), "queued asynchronous resume");
    REQUIRE(reap_until(child, &status, started + 4000), "state writer exits before ack timeout");
    child = -1;
    REQUIRE(WIFEXITED(status) && WEXITSTATUS(status) == 0 &&
            read(reports[0], &result, sizeof(result)) == (ssize_t)sizeof(result) &&
            result.written == 7 && result.error == 0 && result.reserved == 0 &&
            within_deadline(started, 4000) && !interrupted, "successful bounded freezer cycle");
    REQUIRE(event_empty(event_fd), "no queued duplicate after one PM cycle");
    passed = true;

cleanup:
    if (child > 0) {
        (void)kill(child, SIGKILL);
        /* Kernel work can defer signals: bound reaping; outer QEMU timeout is mandatory. */
        if (reap_until(child, &status, milliseconds() + 25000))
            child = -1;
        else {
            fputs("FAIL HDF PM: writer not reaped; pm_test restoration unsafe while in flight\n", stderr);
            passed = false;
        }
    }
    if (restore_needed && child <= 0 &&
        (!write_test_mode(pm_fd, previous) || !test_mode_is(pm_fd, previous))) {
        fputs("FAIL HDF PM: pm_test restoration/readback failed\n", stderr);
        passed = false;
    }
    if (listening && ioctl(event_fd, HDF_LISTEN_EVENT_STOP, 0UL) != 0)
        passed = false;
    if (reports[0] >= 0) close(reports[0]);
    if (reports[1] >= 0) close(reports[1]);
    if (state_fd >= 0) close(state_fd);
    if (event_fd >= 0) close(event_fd);
    if (pm_fd >= 0) close(pm_fd);
    alarm(0);
    if (!passed) {
        fprintf(stderr, "FAIL HDF PM: %s (errno=%d)\n", failure, errno);
        return 1;
    }
    puts("PASS: HDF PM real queued suspend resize/retry, one token ack, async resume; pm_test restored");
    return 0;
}
