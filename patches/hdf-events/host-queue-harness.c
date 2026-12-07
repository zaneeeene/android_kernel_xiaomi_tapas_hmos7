/* SPDX-License-Identifier: MIT
 * HOST FIXTURES ONLY: tests inject exact candidate functions/layouts below.
 * pthreads, allocation accounting, SBuf bytes and user copies are fixtures;
 * no HDF device, Linux kernel, PM operation or product runtime is executed.
 */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "hdf_dlist.h"

#define HDF_LOGE(...) ((void)0)
#define HDF_LOGI(...) ((void)0)
#define EVENT_QUEUE_MAX 100
#define MAX_RW_SIZE (1024 * 1204)
typedef int wait_queue_head_t;
typedef int poll_table;
struct OsalMutex { pthread_mutex_t native; int queue; };
struct HdfSBuf { size_t length, capacity; unsigned char bytes[32]; };
struct HdfDeviceObject { int unused; };
struct HdfDeviceIoClient { struct HdfDeviceObject *device; void *priv; };
struct HdfIoService { void *target; };
struct HdfVNodeAdapter {
    struct HdfIoService ioService;
    char *vNodePath;
    struct OsalMutex mutex;
    struct DListHead clientList;
};
struct file { void *private_data; };
/* IMPORTED_LAYOUTS */

static _Thread_local unsigned int metadata_depth;
static atomic_int frames, buffers, clients, mutexes, peak_frames;
static atomic_int fail_alloc, fail_clone, fail_from, fail_to;
static atomic_int mutex_calls, fail_mutex_at;
static pthread_mutex_t gate_mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_condition = PTHREAD_COND_INITIALIZER;
static bool gate_reached, gate_release;
enum { HOOK_NONE, HOOK_CLONE, HOOK_PAYLOAD, HOOK_DESCRIPTOR, HOOK_FREE };
static atomic_int hook;

static void pause_hook(int point)
{
    int expected = point;
    if (!atomic_compare_exchange_strong(&hook, &expected, HOOK_NONE)) return;
    assert(pthread_mutex_lock(&gate_mutex) == 0);
    gate_reached = true;
    assert(pthread_cond_broadcast(&gate_condition) == 0);
    while (!gate_release) assert(pthread_cond_wait(&gate_condition, &gate_mutex) == 0);
    assert(pthread_mutex_unlock(&gate_mutex) == 0);
}

static void arm_hook(int point)
{
    gate_reached = false;
    gate_release = false;
    atomic_store(&hook, point);
}

static void await_hook(void)
{
    struct timespec until;
    assert(clock_gettime(CLOCK_REALTIME, &until) == 0);
    until.tv_sec += 5;
    assert(pthread_mutex_lock(&gate_mutex) == 0);
    while (!gate_reached) assert(pthread_cond_timedwait(&gate_condition, &gate_mutex, &until) == 0);
    assert(pthread_mutex_unlock(&gate_mutex) == 0);
}

static void release_hook(void)
{
    assert(pthread_mutex_lock(&gate_mutex) == 0);
    gate_release = true;
    assert(pthread_cond_broadcast(&gate_condition) == 0);
    assert(pthread_mutex_unlock(&gate_mutex) == 0);
}

static int OsalMutexInit(struct OsalMutex *mutex)
{
    assert(metadata_depth == 0);
    int call = atomic_fetch_add(&mutex_calls, 1) + 1;
    if (call == atomic_load(&fail_mutex_at)) return HDF_ERR_MALLOC_FAIL;
    mutex->queue = 0;
    assert(pthread_mutex_init(&mutex->native, NULL) == 0);
    atomic_fetch_add(&mutexes, 1);
    return 0;
}
static void OsalMutexLock(struct OsalMutex *mutex)
{
    assert(pthread_mutex_lock(&mutex->native) == 0);
    if (mutex->queue) ++metadata_depth;
}
static void OsalMutexUnlock(struct OsalMutex *mutex)
{
    if (mutex->queue) { assert(metadata_depth > 0); --metadata_depth; }
    assert(pthread_mutex_unlock(&mutex->native) == 0);
}
static void OsalMutexDestroy(struct OsalMutex *mutex)
{
    assert(metadata_depth == 0);
    assert(pthread_mutex_destroy(&mutex->native) == 0);
    atomic_fetch_sub(&mutexes, 1);
}
struct allocation { int client; max_align_t align; };
static void *memory(size_t size, int client)
{
    struct allocation *allocation;
    assert(metadata_depth == 0);
    if (!client && atomic_exchange(&fail_alloc, 0)) return NULL;
    allocation = calloc(1, sizeof(*allocation) + size);
    assert(allocation != NULL);
    allocation->client = client;
    if (client) atomic_fetch_add(&clients, 1);
    else {
        int current = atomic_fetch_add(&frames, 1) + 1;
        int peak = atomic_load(&peak_frames);
        while (peak < current && !atomic_compare_exchange_weak(&peak_frames, &peak, current)) {}
        assert(current <= EVENT_QUEUE_MAX);
    }
    return allocation + 1;
}
static void *OsalMemAlloc(size_t size) { return memory(size, 0); }
static void *OsalMemCalloc(size_t size) { return memory(size, 1); }
static void OsalMemFree(void *pointer)
{
    struct allocation *allocation;
    if (!pointer) return;
    assert(metadata_depth == 0);
    allocation = (struct allocation *)pointer - 1;
    if (allocation->client) atomic_fetch_sub(&clients, 1);
    else { pause_hook(HOOK_FREE); atomic_fetch_sub(&frames, 1); }
    free(allocation);
}
static size_t HdfSbufGetDataSize(const struct HdfSBuf *sbuf) { return sbuf ? sbuf->length : 0; }
static size_t HdfSbufGetCapacity(const struct HdfSBuf *sbuf) { return sbuf ? sbuf->capacity : 0; }
static const void *HdfSbufGetData(const struct HdfSBuf *sbuf) { return sbuf->bytes; }
static struct HdfSBuf *HdfSbufCopy(const struct HdfSBuf *sbuf)
{
    struct HdfSBuf *copy;
    assert(metadata_depth == 0);
    pause_hook(HOOK_CLONE);
    if (atomic_exchange(&fail_clone, 0)) return NULL;
    copy = malloc(sizeof(*copy));
    assert(copy && sbuf->length <= sizeof(copy->bytes));
    *copy = *sbuf;
    atomic_fetch_add(&buffers, 1);
    return copy;
}
static void HdfSbufRecycle(struct HdfSBuf *sbuf)
{
    assert(metadata_depth == 0);
    atomic_fetch_sub(&buffers, 1);
    free(sbuf);
}
static int CopyFromUser(void *target, const void *source, size_t count)
{
    assert(metadata_depth == 0);
    if (atomic_exchange(&fail_from, 0)) return 1;
    memcpy(target, source, count);
    return 0;
}
static int CopyToUser(void *target, const void *source, size_t count)
{
    int point = count == sizeof(struct HdfWriteReadBuf) ? HOOK_DESCRIPTOR : HOOK_PAYLOAD;
    int expected = point;
    assert(metadata_depth == 0);
    pause_hook(point);
    if (atomic_compare_exchange_strong(&fail_to, &expected, 0)) return 1;
    memcpy(target, source, count);
    return 0;
}
static void init_waitqueue_head(wait_queue_head_t *wait) { *wait = 0; }
static void wake_up_interruptible(wait_queue_head_t *wait) { (void)wait; }
static void poll_wait(struct file *file, wait_queue_head_t *wait, poll_table *table)
{ (void)file; (void)wait; (void)table; }
static void *OsalGetFilePriv(struct file *file) { return file->private_data; }
/* IMPORTED_FUNCTIONS */

static struct HdfDeviceObject device;
static struct HdfVNodeAdapter adapter;
static struct HdfSBuf data = {.length = 8, .capacity = 32, .bytes = {1,2,3,4,5,6,7,8}};

static struct HdfVNodeAdapterClient *client_new(void)
{
    struct HdfVNodeAdapterClient *client = HdfNewVNodeAdapterClient(&adapter);
    assert(client);
    client->mutex.queue = 1;
    HdfVNodeAdapterClientStartListening(client);
    return client;
}
static void begin(void)
{
    assert(OsalMutexInit(&adapter.mutex) == 0);
    DListHeadInit(&adapter.clientList);
    adapter.ioService.target = &device;
}
static void end(void)
{
    assert(DListIsEmpty(&adapter.clientList));
    OsalMutexDestroy(&adapter.mutex);
    assert(atomic_load(&frames) == 0 && atomic_load(&buffers) == 0);
    assert(atomic_load(&clients) == 0 && atomic_load(&mutexes) == 0);
}
static int send_event(struct HdfVNodeAdapterClient *client, unsigned int id)
{ return HdfDeviceSendEventToClient(&client->ioServiceClient, id, &data); }
struct read_job {
    struct HdfVNodeAdapterClient *client;
    struct HdfWriteReadBuf wire;
    unsigned char bytes[32];
    int result;
    atomic_int entered, done;
};
static void read_init(struct read_job *job, struct HdfVNodeAdapterClient *client, uint32_t size)
{
    memset(job, 0, sizeof(*job));
    job->client = client;
    memset(job->bytes, 0xa5, sizeof(job->bytes));
    job->wire.readSize = size;
    job->wire.readBuffer = (uintptr_t)job->bytes;
    job->wire.cmdCode = -123;
}
static void *read_thread(void *opaque)
{
    struct read_job *job = opaque;
    atomic_store(&job->entered, 1);
    job->result = HdfVNodeAdapterReadDevEvent(job->client, (uintptr_t)&job->wire);
    atomic_store(&job->done, 1);
    return NULL;
}
static int read_event(struct HdfVNodeAdapterClient *client, int expected)
{
    struct read_job job;
    read_init(&job, client, sizeof(job.bytes));
    read_thread(&job);
    assert(job.result == expected);
    if (!expected) {
        assert(job.wire.readConsumed == data.length);
        assert(memcmp(job.bytes, data.bytes, data.length) == 0);
    }
    return job.wire.cmdCode;
}
struct send_job { struct HdfVNodeAdapterClient *client; int result; unsigned int id; };
static void *send_thread(void *opaque)
{
    struct send_job *job = opaque;
    job->result = send_event(job->client, job->id);
    return NULL;
}
static void *stop_thread(void *client) { HdfVNodeAdapterClientStopListening(client); return NULL; }
static void *close_thread(void *client) { HdfDestoryVNodeAdapterClient(client); return NULL; }
static void spawn(pthread_t *thread, void *(*entry)(void *), void *argument)
{ assert(pthread_create(thread, NULL, entry, argument) == 0); }
static void join(pthread_t thread) { assert(pthread_join(thread, NULL) == 0); }

static void wire_contract(void)
{
    struct HdfVNodeAdapterClient *client = client_new();
    struct read_job job;
    struct HdfWriteReadBuf expected;
    assert(read_event(client, HDF_DEV_ERR_NODATA) == -123);
    assert(send_event(client, 0xfade) == 0);
    read_init(&job, client, 1);
    memcpy(&expected, &job.wire, sizeof(expected)); expected.readSize = 8;
    read_thread(&job);
    assert(job.result == HDF_DEV_ERR_NORANGE && memcmp(&job.wire, &expected, sizeof(expected)) == 0);
    for (size_t i = 0; i < sizeof(job.bytes); ++i) assert(job.bytes[i] == 0xa5);
    assert(client->eventQueueSize == 1 && client->eventCount == 1);
    assert(read_event(client, 0) == 0xfade);
    assert(read_event(client, HDF_DEV_ERR_NODATA) == -123);
    assert(HdfVNodeAdapterReadDevEvent(client, 0) == HDF_ERR_INVALID_PARAM);
    assert(send_event(client, 11) == 0);
    read_init(&job, client, MAX_RW_SIZE + 1); read_thread(&job);
    assert(job.result == HDF_ERR_INVALID_PARAM && client->eventQueueSize == 1);
    atomic_store(&fail_from, 1); read_init(&job, client, 32); read_thread(&job);
    assert(job.result == HDF_FAILURE && client->eventQueueSize == 1);
    assert(read_event(client, 0) == 11);
    HdfDestoryVNodeAdapterClient(client);
}
static void copy_errors(void)
{
    struct HdfVNodeAdapterClient *client = client_new();
    struct read_job job;
    struct HdfWriteReadBuf original;
    for (int point = HOOK_PAYLOAD; point <= HOOK_DESCRIPTOR; ++point) {
        assert(send_event(client, point) == 0);
        read_init(&job, client, 32); memcpy(&original, &job.wire, sizeof(original));
        atomic_store(&fail_to, point); read_thread(&job);
        assert(job.result == HDF_ERR_IO && memcmp(&job.wire, &original, sizeof(original)) == 0);
        assert(client->eventCount == 1 && client->eventQueueSize == 1);
        assert(read_event(client, 0) == point);
    }
    HdfDestoryVNodeAdapterClient(client);
}
static void publication(bool cancel)
{
    struct HdfVNodeAdapterClient *client = client_new();
    struct send_job job = {.client = client, .id = 11}; pthread_t producer;
    arm_hook(HOOK_CLONE); spawn(&producer, send_thread, &job); await_hook();
    assert(client->eventQueueSize == 0 && client->eventCount == 1);
    assert(read_event(client, HDF_DEV_ERR_NODATA) == -123);
    if (cancel) { HdfVNodeAdapterClientStopListening(client); HdfVNodeAdapterClientStartListening(client); }
    release_hook(); join(producer); assert(job.result == 0);
    if (cancel) {
        assert(read_event(client, HDF_DEV_ERR_NODATA) == -123 && client->eventCount == 0);
        assert(send_event(client, 12) == 0); assert(read_event(client, 0) == 12);
    } else assert(read_event(client, 0) == 11);
    HdfDestoryVNodeAdapterClient(client);
}
static void read_stop_restart(bool fail)
{
    struct HdfVNodeAdapterClient *client = client_new();
    struct read_job job; pthread_t reader;
    assert(send_event(client, 21) == 0); read_init(&job, client, 32);
    arm_hook(HOOK_PAYLOAD); if (fail) atomic_store(&fail_to, HOOK_PAYLOAD);
    spawn(&reader, read_thread, &job); await_hook();
    assert(client->eventCount == 1 && client->eventQueueSize == 0 && atomic_load(&frames) == 1);
    /* No producer waits for the reader: both send calls must finish here. */
    assert(send_event(client, 22) == 0);
    HdfVNodeAdapterClientStopListening(client);
    assert(client->eventQueueSize == 0 && client->eventCount == 1 && atomic_load(&frames) == 1);
    HdfVNodeAdapterClientStartListening(client);
    HdfVNodeAdapterClientExitListening(client);
    HdfVNodeAdapterClientStartListening(client);
    assert(send_event(client, 23) == 0);
    release_hook(); join(reader);
    assert(job.result == (fail ? HDF_ERR_IO : HDF_SUCCESS));
    assert(client->eventQueueSize == 1 && client->eventCount == 1);
    assert(read_event(client, 0) == 23);
    HdfDestoryVNodeAdapterClient(client);
}
static void serialized_retry(void)
{
    struct HdfVNodeAdapterClient *client = client_new();
    struct read_job first, second; pthread_t one, two;
    assert(send_event(client, 31) == 0); assert(send_event(client, 32) == 0);
    read_init(&first, client, 1); read_init(&second, client, 32);
    arm_hook(HOOK_DESCRIPTOR); spawn(&one, read_thread, &first); await_hook();
    spawn(&two, read_thread, &second);
    assert(send_event(client, 33) == 0);
    release_hook(); join(one); join(two);
    assert(first.result == HDF_DEV_ERR_NORANGE && second.result == 0 && second.wire.cmdCode == 31);
    assert(read_event(client, 0) == 32); assert(read_event(client, 0) == 33);
    HdfDestoryVNodeAdapterClient(client);
}
static void capacity(void)
{
    struct HdfVNodeAdapterClient *client = client_new();
    for (unsigned int i = 0; i < 150; ++i) assert(send_event(client, i) == 0);
    assert(client->eventQueueSize == EVENT_QUEUE_MAX && client->eventCount == EVENT_QUEUE_MAX);
    for (int i = 50; i < 150; ++i) assert(read_event(client, 0) == i);
    assert(atomic_load(&peak_frames) == EVENT_QUEUE_MAX);
    for (unsigned int i = 0; i < 100; ++i) assert(send_event(client, i) == 0);
    HdfVNodeAdapterClientStopListening(client); HdfVNodeAdapterClientStartListening(client);
    assert(client->eventQueueSize == 0 && client->eventCount == 0);
    assert(send_event(client, 151) == 0); assert(read_event(client, 0) == 151);
    HdfDestoryVNodeAdapterClient(client);
}
static void retired_capacity(void)
{
    struct HdfVNodeAdapterClient *client = client_new(); pthread_t stopper;
    for (unsigned int i = 0; i < 100; ++i) assert(send_event(client, i) == 0);
    arm_hook(HOOK_FREE); spawn(&stopper, stop_thread, client); await_hook();
    assert(client->eventQueueSize == 0 && client->eventCount == 100);
    HdfVNodeAdapterClientStartListening(client);
    assert(send_event(client, 200) == HDF_DEV_ERR_NO_MEMORY);
    release_hook(); join(stopper); assert(client->eventCount == 0);
    assert(send_event(client, 201) == 0); assert(read_event(client, 0) == 201);
    HdfDestoryVNodeAdapterClient(client);
}
static void pinned_capacity(void)
{
    struct HdfVNodeAdapterClient *client = client_new(); struct read_job job; pthread_t reader;
    for (unsigned int i = 0; i < 100; ++i) assert(send_event(client, i) == 0);
    read_init(&job, client, 32); arm_hook(HOOK_PAYLOAD); spawn(&reader, read_thread, &job); await_hook();
    assert(send_event(client, 100) == 0 && client->eventCount == 100);
    release_hook(); join(reader); assert(job.result == 0 && job.wire.cmdCode == 0);
    for (int i = 2; i <= 100; ++i) assert(read_event(client, 0) == i);
    HdfDestoryVNodeAdapterClient(client);
}
static void allocation_errors(void)
{
    struct HdfVNodeAdapterClient *client = client_new();
    atomic_store(&fail_alloc, 1); assert(send_event(client, 1) == HDF_DEV_ERR_NO_MEMORY);
    assert(client->eventCount == 0 && atomic_load(&frames) == 0);
    atomic_store(&fail_clone, 1); assert(send_event(client, 2) == HDF_DEV_ERR_NO_MEMORY);
    assert(client->eventCount == 0 && atomic_load(&frames) == 0);
    size_t capacity_saved = data.capacity;
    data.capacity = MAX_RW_SIZE + 1; assert(send_event(client, 3) == HDF_ERR_INVALID_PARAM);
    data.capacity = 1; assert(send_event(client, 4) == HDF_ERR_INVALID_PARAM);
    data.capacity = capacity_saved;
    assert(client->eventCount == 0 && client->eventQueueSize == 0);
    HdfDestoryVNodeAdapterClient(client);
    for (int fail = 1; fail <= 3; ++fail) {
        atomic_store(&mutex_calls, 0); atomic_store(&fail_mutex_at, fail);
        assert(HdfNewVNodeAdapterClient(&adapter) == NULL);
        assert(atomic_load(&clients) == 0 && atomic_load(&mutexes) == 1);
    }
    atomic_store(&fail_mutex_at, 0);
}
static void close_reader(void)
{
    struct HdfVNodeAdapterClient *client = client_new(); struct read_job job; pthread_t reader, closer;
    assert(send_event(client, 51) == 0); read_init(&job, client, 32);
    arm_hook(HOOK_PAYLOAD); atomic_store(&fail_to, HOOK_PAYLOAD);
    spawn(&reader, read_thread, &job); await_hook();
    spawn(&closer, close_thread, client);
    /* Reader retains its event until released; no owner can free it early. */
    assert(atomic_load(&frames) == 1);
    release_hook(); join(reader); join(closer);
    assert(job.result == HDF_ERR_IO && atomic_load(&frames) == 0);
}
static void paths_and_poll(void)
{
    struct HdfVNodeAdapterClient *a = client_new(), *b = client_new();
    struct file file = {.private_data = a};
    HdfVNodeAdapterClientStopListening(b);
    assert(HdfVNodeAdapterSendDevEvent(&adapter, NULL, 61, &data) == 0);
    assert(HdfVNodeAdapterPoll(&file, NULL) == POLLIN);
    assert(read_event(a, 0) == 61); assert(read_event(b, HDF_DEV_ERR_NODATA) == -123);
    assert(send_event(b, 62) == 0 && b->eventCount == 0);
    HdfVNodeAdapterClientWakeup(a); assert(HdfVNodeAdapterPoll(&file, NULL) == POLLIN);
    assert(HdfVNodeAdapterPoll(&file, NULL) == 0);
    assert(send_event(a, 63) == 0); HdfVNodeAdapterClientExitListening(a);
    assert(HdfVNodeAdapterPoll(&file, NULL) == POLLHUP);
    assert(read_event(a, HDF_DEV_ERR_NODATA) == -123);
    HdfVNodeAdapterClientStartListening(a); assert(HdfVNodeAdapterPoll(&file, NULL) == 0);
    assert(send_event(a, 64) == 0); /* Unread final close must drain it. */
    HdfDestoryVNodeAdapterClient(a); HdfDestoryVNodeAdapterClient(b);
}
int main(int argc, char **argv)
{
    assert(argc == 2); begin();
    if (!strcmp(argv[1], "wire")) wire_contract();
    else if (!strcmp(argv[1], "copy-errors")) copy_errors();
    else if (!strcmp(argv[1], "publication")) publication(false);
    else if (!strcmp(argv[1], "producer-epoch")) publication(true);
    else if (!strcmp(argv[1], "read-epoch-error")) read_stop_restart(true);
    else if (!strcmp(argv[1], "read-epoch-success")) read_stop_restart(false);
    else if (!strcmp(argv[1], "serialized-retry")) serialized_retry();
    else if (!strcmp(argv[1], "capacity")) capacity();
    else if (!strcmp(argv[1], "retired-capacity")) retired_capacity();
    else if (!strcmp(argv[1], "pinned-capacity")) pinned_capacity();
    else if (!strcmp(argv[1], "allocation-errors")) allocation_errors();
    else if (!strcmp(argv[1], "close-reader")) close_reader();
    else if (!strcmp(argv[1], "paths-poll")) paths_and_poll();
    else assert(false);
    end(); puts("PASS host fixture case; no kernel execution"); return 0;
}
