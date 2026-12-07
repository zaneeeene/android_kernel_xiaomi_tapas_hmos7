// SPDX-License-Identifier: MIT
/* Real HDF ioctls, only as PID 1's child in the nonce-bound disposable QEMU VM.
 * Source contracts: hdf_io_service.h, hdf_vnode_adapter.c, devmgr_service_start.c,
 * devsvc_manager.c, devmgr_service.c and the minimal config/hdf.hcs in patch 0003.
 * This file supplies wire declarations/serialization, never a mock HDF service.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <unistd.h>

#ifndef HMOS_VM_NONCE
#define HMOS_VM_NONCE "compile-only-unconfigured"
#endif

#define CHECK(x) do { if (!(x)) { \
    fprintf(stderr, "FAIL HDF line %d: %s (errno=%d)\n", __LINE__, #x, errno); \
    exit(1); } } while (0)

#define HDF_WRITE_READ         _IO('b', 1)
#define HDF_READ_DEV_EVENT     _IO('b', 2)
#define HDF_LISTEN_EVENT_START _IO('b', 3)
#define HDF_LISTEN_EVENT_STOP  _IO('b', 4)
#define HDF_LISTEN_EVENT_WAKEUP _IO('b', 5)
#define HDF_LISTEN_EVENT_EXIT  _IO('b', 6)
#define HDF_MAX_RW_SIZE (1024U * 1204U) /* Exact current source bound, not 1 MiB. */
#define REPLY_CAPACITY 8192U
#define CANARY UINT64_C(0x4e2dc0015ab31f79)

struct hdf_write_read {
    uint32_t write_size;
    uint32_t write_consumed;
    uint64_t write_buffer;
    uint32_t read_size;
    uint32_t read_consumed;
    uint64_t read_buffer;
    int32_t command;
};

_Static_assert(sizeof(struct hdf_write_read) == 40, "AArch64 descriptor size");
_Static_assert(_Alignof(struct hdf_write_read) == 8, "AArch64 descriptor alignment");
_Static_assert(offsetof(struct hdf_write_read, write_buffer) == 8, "write pointer offset");
_Static_assert(offsetof(struct hdf_write_read, read_size) == 16, "read size offset");
_Static_assert(offsetof(struct hdf_write_read, read_buffer) == 24, "read pointer offset");
_Static_assert(offsetof(struct hdf_write_read, command) == 32, "command offset");
_Static_assert(HDF_WRITE_READ == 0x6201 && HDF_READ_DEV_EVENT == 0x6202, "raw ioctl wire values");
_Static_assert(HDF_LISTEN_EVENT_START == 0x6203 && HDF_LISTEN_EVENT_STOP == 0x6204,
               "listener wire values");
_Static_assert(HDF_LISTEN_EVENT_WAKEUP == 0x6205 && HDF_LISTEN_EVENT_EXIT == 0x6206,
               "listener wire values");

struct raw_sbuf {
    const unsigned char *bytes;
    size_t length;
    size_t position;
};

struct reply {
    uint64_t before;
    unsigned char bytes[REPLY_CAPACITY];
    uint64_t after;
};

static size_t read_file(const char *path, unsigned char *bytes, size_t capacity)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    ssize_t count;
    CHECK(fd >= 0);
    count = read(fd, bytes, capacity);
    CHECK(count >= 0 && (size_t)count < capacity);
    CHECK(close(fd) == 0);
    return (size_t)count;
}

static void require_disposable_vm(int argc, char **argv)
{
    struct utsname machine;
    struct stat marker;
    unsigned char bytes[4096];
    const uint16_t little_endian = 1;
    size_t length, offset;
    bool bootarg = false, compatible = false;
    char *saved = NULL, *word;

    CHECK(argc == 2 && strcmp(argv[1], "--disposable-test-kernel") == 0);
    CHECK(getuid() == 0 && geteuid() == 0 && getpid() > 1 && getppid() == 1);
    CHECK(uname(&machine) == 0 && strcmp(machine.machine, "aarch64") == 0);
    CHECK(*(const unsigned char *)&little_endian == 1);
    CHECK(strlen(HMOS_VM_NONCE) == 32 && strspn(HMOS_VM_NONCE, "0123456789abcdef") == 32);
    CHECK(lstat("/hmos-vm-only", &marker) == 0 && S_ISREG(marker.st_mode));
    CHECK(marker.st_uid == 0 && marker.st_size == 33);
    length = read_file("/hmos-vm-only", bytes, sizeof(bytes));
    CHECK(length == 33 && memcmp(bytes, HMOS_VM_NONCE "\n", 33) == 0);
    length = read_file("/proc/cmdline", bytes, sizeof(bytes));
    bytes[length] = '\0';
    for (word = strtok_r((char *)bytes, " \t\n", &saved); word;
         word = strtok_r(NULL, " \t\n", &saved)) {
        if (strcmp(word, "hmos.disposable_vm=1") == 0)
            bootarg = true;
    }
    CHECK(bootarg);
    length = read_file("/sys/firmware/devicetree/base/compatible", bytes, sizeof(bytes));
    for (offset = 0; offset < length;) {
        const unsigned char *end = memchr(bytes + offset, '\0', length - offset);
        CHECK(end != NULL);
        if (strcmp((const char *)bytes + offset, "linux,dummy-virt") == 0)
            compatible = true;
        offset = (size_t)(end - bytes) + 1;
    }
    CHECK(compatible);
    /* Arm only after environment admission; the child has no power-write path. */
    alarm(20);
}

static int open_published_node(const char *name)
{
    char sysfs[128], node[128], extra;
    unsigned int major_number, minor_number;
    struct stat identity;
    FILE *file;
    int converted, fd;

    CHECK(snprintf(sysfs, sizeof(sysfs), "/sys/class/hdf/%s/dev", name) < (int)sizeof(sysfs));
    CHECK(snprintf(node, sizeof(node), "/dev/hdf/%s", name) < (int)sizeof(node));
    file = fopen(sysfs, "r");
    CHECK(file != NULL);
    converted = fscanf(file, "%u:%u %c", &major_number, &minor_number, &extra);
    CHECK(fclose(file) == 0);
    CHECK(converted == 2 && major_number <= 4095 && minor_number <= 1048575);
    fd = open(node, O_RDWR | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
    CHECK(fd >= 0 && fstat(fd, &identity) == 0 && S_ISCHR(identity.st_mode));
    CHECK(major(identity.st_rdev) == major_number && minor(identity.st_rdev) == minor_number);
    printf("HDF node: %s matches published sysfs device number\n", name);
    return fd;
}

static const unsigned char *raw_take(struct raw_sbuf *raw, size_t count)
{
    const unsigned char *result;
    size_t aligned;
    CHECK(count <= SIZE_MAX - 3);
    aligned = (count + 3) & ~(size_t)3;
    CHECK(raw->position <= raw->length && aligned <= raw->length - raw->position);
    result = raw->bytes + raw->position;
    raw->position += aligned;
    return result;
}

static uint32_t raw_u32(struct raw_sbuf *raw)
{
    uint32_t value;
    memcpy(&value, raw_take(raw, sizeof(value)), sizeof(value));
    return value;
}

static uint16_t raw_u16(struct raw_sbuf *raw)
{
    uint16_t value;
    memcpy(&value, raw_take(raw, sizeof(value)), sizeof(value));
    return value; /* The other two alignment bytes have no asserted value. */
}

static const char *raw_string(struct raw_sbuf *raw)
{
    uint32_t length = raw_u32(raw);
    const unsigned char *value;
    if (length == 0)
        return NULL;
    CHECK(length <= 256);
    value = raw_take(raw, length);
    CHECK(memchr(value, '\0', length) == value + length - 1);
    return (const char *)value;
}

static struct raw_sbuf manager_call(int fd, int32_t command, const void *data,
                                   uint32_t data_size, struct reply *reply)
{
    struct hdf_write_read wire = {
        .write_size = data_size, .write_buffer = (uintptr_t)data,
        .read_size = sizeof(reply->bytes), .read_buffer = (uintptr_t)reply->bytes,
        .command = command,
    };
    reply->before = CANARY;
    reply->after = CANARY;
    memset(reply->bytes, 0xa5, sizeof(reply->bytes));
    CHECK(ioctl(fd, HDF_WRITE_READ, &wire) == 0);
    CHECK(wire.write_consumed == 0 && wire.read_consumed <= sizeof(reply->bytes));
    CHECK(reply->before == CANARY && reply->after == CANARY);
    return (struct raw_sbuf){reply->bytes, wire.read_consumed, 0};
}

static uint32_t test_manager_enumeration(int fd)
{
    struct reply reply;
    struct raw_sbuf raw = manager_call(fd, 3, NULL, 0, &reply);
    const char *name;
    unsigned int services = 0, hosts = 0, devices = 0;
    uint32_t service_device_id = 0, device_class = 1;

    while ((name = raw_string(&raw)) != NULL) {
        uint16_t class_id = raw_u16(&raw);
        uint32_t device_id = raw_u32(&raw);
        CHECK(++services <= 16);
        CHECK(strcmp(name, "hdf_kevent") == 0 && class_id == 1);
        service_device_id = device_id;
    }
    CHECK(services == 1 && raw.position == raw.length);

    raw = manager_call(fd, 2, &device_class, sizeof(device_class), &reply);
    name = raw_string(&raw);
    CHECK(name != NULL && strcmp(name, "hdf_kevent") == 0);
    CHECK(raw_string(&raw) == NULL && raw.position == raw.length);

    raw = manager_call(fd, 4, NULL, 0, &reply);
    while ((name = raw_string(&raw)) != NULL) {
        uint32_t host_id, count;
        CHECK(++hosts <= 16 && strcmp(name, "hdf_kevent_host") == 0);
        host_id = raw_u32(&raw);
        count = raw_u32(&raw);
        CHECK(count == 1);
        for (uint32_t index = 0; index < count; ++index) {
            uint32_t device_id;
            name = raw_string(&raw);
            CHECK(name != NULL && strcmp(name, "kevent_node") == 0);
            device_id = raw_u32(&raw);
            CHECK(device_id == service_device_id);
            name = raw_string(&raw);
            CHECK(name != NULL && strcmp(name, "hdf_kevent") == 0);
            ++devices;
        }
        printf("HDF manager: host=%u device-count=%u (IDs cross-checked with service list)\n", host_id, count);
    }
    CHECK(hosts == 1 && devices == 1 && raw.position == raw.length);
    return service_device_id;
}

static void expect_error(int fd, unsigned long command, void *argument, int error)
{
    errno = 0;
    CHECK(ioctl(fd, command, argument) == -1 && errno == error);
}

static void control(int fd, unsigned long command)
{
    CHECK(ioctl(fd, command, 0UL) == 0);
}

static void expect_poll(int fd, short events)
{
    struct pollfd probe = {.fd = fd, .events = POLLIN};
    int count = poll(&probe, 1, 0);
    CHECK(count == (events ? 1 : 0) && probe.revents == events);
}

static void empty_event(int fd)
{
    unsigned char payload[64];
    struct hdf_write_read wire = {
        .read_size = sizeof(payload), .read_buffer = (uintptr_t)payload,
        .command = 0x12345678,
    };
    struct hdf_write_read before;
    memcpy(&before, &wire, sizeof(wire));
    memset(payload, 0xa5, sizeof(payload));
    expect_error(fd, HDF_READ_DEV_EVENT, &wire, 207);
    CHECK(memcmp(&before, &wire, sizeof(wire)) == 0);
    for (size_t index = 0; index < sizeof(payload); ++index)
        CHECK(payload[index] == 0xa5);
}

static void test_listener(int fd, int other)
{
    expect_poll(fd, 0);
    empty_event(fd);
    control(fd, HDF_LISTEN_EVENT_WAKEUP); /* RUNNING: no wakeup accumulated. */
    expect_poll(fd, 0);
    control(fd, HDF_LISTEN_EVENT_START);
    control(fd, HDF_LISTEN_EVENT_START);
    expect_poll(fd, 0);
    control(fd, HDF_LISTEN_EVENT_WAKEUP);
    expect_poll(other, 0); /* Separate open instances must stay independent. */
    expect_poll(fd, POLLIN);
    expect_poll(fd, 0);
    empty_event(fd); /* WAKEUP is readiness, not a queued system event. */
    control(fd, HDF_LISTEN_EVENT_WAKEUP);
    control(fd, HDF_LISTEN_EVENT_WAKEUP);
    expect_poll(fd, POLLIN);
    expect_poll(fd, POLLIN);
    expect_poll(fd, 0);
    control(fd, HDF_LISTEN_EVENT_STOP);
    control(fd, HDF_LISTEN_EVENT_WAKEUP); /* STOPPED: ignored, no HUP. */
    expect_poll(fd, 0);
    empty_event(fd);
    control(fd, HDF_LISTEN_EVENT_START);
    control(fd, HDF_LISTEN_EVENT_EXIT);
    expect_poll(fd, POLLHUP);
    control(fd, HDF_LISTEN_EVENT_EXIT);
    expect_poll(fd, POLLHUP);
    expect_poll(other, 0);
}

static void test_invalid_transport(int fd)
{
    long page_size = sysconf(_SC_PAGESIZE);
    struct hdf_write_read wire = {0};
    unsigned char byte;
    void *bad;
    CHECK(page_size > 0);
    bad = mmap(NULL, (size_t)page_size, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    CHECK(bad != MAP_FAILED);
    expect_error(fd, _IO('b', 7), NULL, 1); /* HDF_FAILURE, not ENOTTY. */
    expect_error(fd, _IOWR('b', 1, struct hdf_write_read), &wire, 1);
    expect_error(fd, HDF_WRITE_READ, NULL, 3);
    expect_error(fd, HDF_WRITE_READ, bad, 1);
    expect_error(fd, HDF_READ_DEV_EVENT, NULL, 3);
    expect_error(fd, HDF_READ_DEV_EVENT, bad, 1);
    wire.write_size = HDF_MAX_RW_SIZE + 1;
    expect_error(fd, HDF_WRITE_READ, &wire, 3);
    wire.write_size = 0;
    wire.read_size = HDF_MAX_RW_SIZE + 1;
    expect_error(fd, HDF_WRITE_READ, &wire, 3);
    expect_error(fd, HDF_READ_DEV_EVENT, &wire, 3);
    wire.read_size = 0;
    wire.write_size = 4;
    wire.write_buffer = (uintptr_t)bad;
    expect_error(fd, HDF_WRITE_READ, &wire, 1);
    errno = 0;
    CHECK(read(fd, &byte, sizeof(byte)) == -1 && errno == EINVAL);
    CHECK(munmap(bad, (size_t)page_size) == 0);
}

static void test_manager_errors(int fd)
{
    unsigned char reply[16];
    struct hdf_write_read wire = {.command = INT32_MAX};
    long page_size = sysconf(_SC_PAGESIZE);
    void *bad;
    expect_error(fd, HDF_WRITE_READ, &wire, 1); /* Unknown manager service cmd. */
    wire.command = 2; /* Missing class item cannot produce a valid class query. */
    expect_error(fd, HDF_WRITE_READ, &wire, 1);
    memset(reply, 0xa5, sizeof(reply));
    wire.command = 3;
    wire.read_size = 1;
    wire.read_buffer = (uintptr_t)reply;
    expect_error(fd, HDF_WRITE_READ, &wire, 17); /* NORANGE collapses to HDF_ERR_IO. */
    for (size_t index = 0; index < sizeof(reply); ++index)
        CHECK(reply[index] == 0xa5);
    CHECK(page_size > 0);
    bad = mmap(NULL, (size_t)page_size, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    CHECK(bad != MAP_FAILED);
    wire.read_size = REPLY_CAPACITY;
    wire.read_buffer = (uintptr_t)bad;
    expect_error(fd, HDF_WRITE_READ, &wire, 17);
    CHECK(munmap(bad, (size_t)page_size) == 0);
}

static void test_zero_token_ack_reply(int fd)
{
    uint64_t token = 0;
    struct reply reply = {.before = CANARY, .after = CANARY};
    struct hdf_write_read wire = {
        .write_size = sizeof(token), .write_buffer = (uintptr_t)&token, .command = 1,
        .read_size = sizeof(reply.bytes), .read_buffer = (uintptr_t)reply.bytes,
    };
    memset(reply.bytes, 0xa5, sizeof(reply.bytes));
    /* No pending token is completed. The generic device dispatcher must discard
     * its private client-context prefix, returning no internal address or data. */
    CHECK(ioctl(fd, HDF_WRITE_READ, &wire) == 0);
    CHECK(wire.write_consumed == 0 && wire.read_consumed == 0);
    CHECK(reply.before == CANARY && reply.after == CANARY);
    for (size_t index = 0; index < sizeof(reply.bytes); ++index)
        CHECK(reply.bytes[index] == 0xa5);
}

int main(int argc, char **argv)
{
    int manager, manager_other, event, event_other;
    require_disposable_vm(argc, argv);
    setvbuf(stdout, NULL, _IONBF, 0);
    puts("HDF TEST START: guarded disposable QEMU minimal-HCS transport");
    manager = open_published_node("dev_mgr");
    event = open_published_node("hdf_kevent");
    manager_other = open_published_node("dev_mgr");
    event_other = open_published_node("hdf_kevent");
    (void)test_manager_enumeration(manager);
    test_manager_errors(manager);
    test_invalid_transport(manager);
    test_invalid_transport(event);
    test_zero_token_ack_reply(event);
    test_listener(manager, manager_other);
    test_listener(event, event_other);
    CHECK(close(manager_other) == 0 && close(event_other) == 0);
    CHECK(close(manager) == 0 && close(event) == 0);
    /* Reopen after listener teardown checks ordinary per-open release/reinit. */
    event = open_published_node("hdf_kevent");
    expect_poll(event, 0);
    empty_event(event);
    CHECK(close(event) == 0);
    alarm(0);
    puts("PASS: HDF real manager SBuf enumeration, vnode listener lifecycle, bounded ioctl errors");
    puts("Not tested: queued system-event payload/resize, synchronous PM completion, enforcement, Tapas hardware or donor runtime");
    return 0;
}
