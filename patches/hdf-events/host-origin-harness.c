/* SPDX-License-Identifier: MIT
 * HOST FIXTURES ONLY. Python injects actual candidate constructors/functions.
 * The complete patched HDF client/service headers are included, not redefined.
 * Linux file/wait objects, OSAL allocation/mutexes and event queue operations
 * below are explicit single-thread host fixtures; no kernel executes.
 */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hdf_device_desc.h"
#include "hdf_event_delivery.h"
#include "hdf_vnode_adapter.h"
#include "osal_sysevent.h"

#define HDF_LOGE(...) ((void)0)
typedef unsigned int wait_queue_head_t;
struct file { void *private_data; };
struct OsalCdev { void *private_data; };
struct HdfSBuf { int host_fixture; };
/* IMPORTED_LAYOUTS */

_Static_assert(HDF_DEVICE_IO_CLIENT_TRANSPORT_UNKNOWN == 0, "zero means unknown");
_Static_assert(HDF_DEVICE_IO_CLIENT_TRANSPORT_VNODE == 1, "vnode origin");
_Static_assert(HDF_DEVICE_IO_CLIENT_TRANSPORT_KERNEL == 2, "kernel origin");
_Static_assert(offsetof(struct HdfDeviceIoClient, device) == 0, "device offset retained");
_Static_assert(offsetof(struct HdfDeviceIoClient, priv) == sizeof(void *), "priv offset retained");
_Static_assert(offsetof(struct HdfDeviceIoClient, transport) == 2 * sizeof(void *), "append only");
_Static_assert(sizeof(void *) != 8 || sizeof(struct HdfDeviceIoClient) == 24, "AArch64 source ABI grows");
_Static_assert(sizeof(struct HdfWriteReadBuf) == 40, "ioctl descriptor unchanged");
_Static_assert(sizeof(struct HdfSysEvent) == 24, "event wire object unchanged");

static unsigned int allocations, frees, live_allocations, live_mutexes, mutex_attempts;
static unsigned int fail_allocation, fail_mutex, opens, releases, stops, sends;
static int32_t open_result;
static enum HdfDeviceIoClientTransport expected_transport;
static struct HdfDeviceObject device;
static struct HdfVNodeAdapter adapter;
static struct HdfSBuf payload;
static int driver_private;

void *OsalMemCalloc(size_t size)
{
    allocations++;
    if (fail_allocation) {
        fail_allocation--;
        return NULL;
    }
    void *result = calloc(1, size);
    assert(result != NULL);
    live_allocations++;
    return result;
}

void OsalMemFree(void *memory)
{
    assert(memory != NULL && live_allocations > 0);
    live_allocations--;
    frees++;
    free(memory);
}

int32_t OsalMutexInit(struct OsalMutex *mutex)
{
    mutex_attempts++;
    if (fail_mutex && mutex_attempts == fail_mutex) {
        return HDF_ERR_MALLOC_FAIL;
    }
    assert(mutex->realMutex == NULL);
    mutex->realMutex = calloc(1, sizeof(unsigned int));
    assert(mutex->realMutex != NULL);
    live_mutexes++;
    return HDF_SUCCESS;
}

int32_t OsalMutexLock(struct OsalMutex *mutex)
{
    assert(mutex != NULL && mutex->realMutex != NULL);
    assert(*(unsigned int *)mutex->realMutex == 0);
    *(unsigned int *)mutex->realMutex = 1;
    return HDF_SUCCESS;
}

int32_t OsalMutexUnlock(struct OsalMutex *mutex)
{
    assert(mutex != NULL && mutex->realMutex != NULL);
    assert(*(unsigned int *)mutex->realMutex == 1);
    *(unsigned int *)mutex->realMutex = 0;
    return HDF_SUCCESS;
}

int32_t OsalMutexDestroy(struct OsalMutex *mutex)
{
    assert(mutex != NULL && mutex->realMutex != NULL && live_mutexes > 0);
    assert(*(unsigned int *)mutex->realMutex == 0);
    free(mutex->realMutex);
    mutex->realMutex = NULL;
    live_mutexes--;
    return HDF_SUCCESS;
}

void HdfSbufFlush(struct HdfSBuf *sbuf) { (void)sbuf; }
static void init_waitqueue_head(wait_queue_head_t *wait) { *wait = 0; }
static void *OsalGetCdevPriv(struct OsalCdev *cdev) { return cdev->private_data; }
static void *OsalGetFilePriv(struct file *file) { return file->private_data; }
static void OsalSetFilePriv(struct file *file, void *value) { file->private_data = value; }

static void HdfVnodeStopEventQueue(struct HdfVNodeAdapterClient *client, uint32_t status,
    enum HdfEventDeliveryCancelReason reason)
{
    assert(reason == HDF_EVENT_CANCEL_CLOSE);
    assert(DListIsEmpty(&client->eventQueue) && client->eventCount == 0);
    assert(client->deliveryEpoch == NULL);
    client->status = status;
    stops++;
}

static int HdfVNodeAdapterSendDevEventNoLock(const struct HdfVNodeAdapter *owner,
    struct HdfVNodeAdapterClient *client, uint32_t id, const struct HdfSBuf *data)
{
    assert(owner == &adapter && client->adapter == owner);
    assert(client->ioServiceClient.transport == HDF_DEVICE_IO_CLIENT_TRANSPORT_VNODE);
    assert(id == 123 && data == &payload);
    sends++;
    return HDF_ERR_DEVICE_BUSY;
}

static int VNodeAdapterSendDevEventToClientTracked(struct HdfVNodeAdapterClient *client,
    uint32_t id, const struct HdfSBuf *data, struct HdfEventDelivery **delivery)
{
    assert(client->adapter == &adapter);
    assert(client->ioServiceClient.transport == HDF_DEVICE_IO_CLIENT_TRANSPORT_VNODE);
    assert(id == 123 && data == &payload && delivery != NULL && *delivery == NULL);
    sends++;
    return HDF_ERR_DEVICE_BUSY;
}

/* IMPORTED_FUNCTIONS */

static int32_t ServiceOpen(struct HdfDeviceIoClient *client)
{
    opens++;
    assert(client->device == &device && client->priv == NULL);
    assert(client->transport == expected_transport);
    client->priv = &driver_private;
    return open_result;
}

static void ServiceRelease(struct HdfDeviceIoClient *client)
{
    releases++;
    assert(client->device == &device && client->priv == &driver_private);
    assert(client->transport == expected_transport);
    client->priv = NULL;
}

static void Begin(void)
{
    static struct IDeviceIoService service = {.Open = ServiceOpen, .Release = ServiceRelease};
    device.service = &service;
    adapter.ioService.target = (struct HdfObject *)&device;
    DListHeadInit(&adapter.clientList);
    assert(OsalMutexInit(&adapter.mutex) == HDF_SUCCESS);
    mutex_attempts = 0;
}

static void End(void)
{
    assert(DListIsEmpty(&adapter.clientList));
    assert(live_allocations == 0 && live_mutexes == 1);
    assert(OsalMutexDestroy(&adapter.mutex) == HDF_SUCCESS);
    assert(live_mutexes == 0);
}

static void KernelSuccess(void)
{
    Begin();
    expected_transport = HDF_DEVICE_IO_CLIENT_TRANSPORT_KERNEL;
    struct HdfIoServiceKClient *client = HdfHdfIoServiceKClientInstance(&device);
    assert(client != NULL && opens == 1 && live_allocations == 1);
    assert(client->client.transport == HDF_DEVICE_IO_CLIENT_TRANSPORT_KERNEL);
    HdfIoServiceAdapterRecycle(&client->ioService);
    assert(releases == 1 && frees == 1);
    End();
}

static void KernelFailure(void)
{
    Begin();
    expected_transport = HDF_DEVICE_IO_CLIENT_TRANSPORT_KERNEL;
    open_result = HDF_ERR_NOT_SUPPORT;
    assert(HdfHdfIoServiceKClientInstance(&device) == NULL);
    assert(opens == 1 && releases == 0 && allocations == 1 && frees == 1);
    End();
}

static void VnodeSuccess(void)
{
    Begin();
    expected_transport = HDF_DEVICE_IO_CLIENT_TRANSPORT_VNODE;
    struct OsalCdev cdev = {.private_data = &adapter};
    struct file file = {0};
    assert(HdfVNodeAdapterOpen(&cdev, &file) == HDF_SUCCESS);
    struct HdfVNodeAdapterClient *client = file.private_data;
    assert(client != NULL && opens == 1 && live_allocations == 1 && live_mutexes == 4);
    assert(adapter.clientList.next == &client->listNode);
    assert(client->ioServiceClient.transport == HDF_DEVICE_IO_CLIENT_TRANSPORT_VNODE);
    assert(HdfDeviceSendEventToClient(&client->ioServiceClient, 123, &payload) == HDF_ERR_DEVICE_BUSY);
    struct HdfEventDelivery *delivery = (void *)&driver_private;
    assert(HdfDeviceSendEventToClientTracked(&client->ioServiceClient, 123, &payload, &delivery) ==
        HDF_ERR_DEVICE_BUSY);
    assert(delivery == NULL && sends == 2);
    assert(HdfVNodeAdapterClose(&cdev, &file) == HDF_SUCCESS);
    assert(file.private_data == NULL && releases == 1 && stops == 1 && frees == 1);
    End();
}

static void VnodeFailure(void)
{
    Begin();
    expected_transport = HDF_DEVICE_IO_CLIENT_TRANSPORT_VNODE;
    open_result = HDF_ERR_NOPERM;
    struct OsalCdev cdev = {.private_data = &adapter};
    struct file file = {0};
    assert(HdfVNodeAdapterOpen(&cdev, &file) == HDF_ERR_NOPERM);
    assert(file.private_data == NULL && opens == 1 && releases == 0 && stops == 1);
    assert(allocations == 1 && frees == 1);
    End();
}

static void AllocationFailures(void)
{
    Begin();
    fail_allocation = 1;
    assert(HdfHdfIoServiceKClientInstance(&device) == NULL);
    assert(opens == 0 && live_allocations == 0);
    fail_allocation = 1;
    assert(HdfNewVNodeAdapterClient(&adapter) == NULL);
    assert(opens == 0 && live_allocations == 0 && live_mutexes == 1);
    for (unsigned int position = 1; position <= 3; position++) {
        mutex_attempts = 0;
        fail_mutex = position;
        assert(HdfNewVNodeAdapterClient(&adapter) == NULL);
        assert(opens == 0 && live_allocations == 0 && live_mutexes == 1);
        assert(DListIsEmpty(&adapter.clientList));
    }
    End();
}

static void UnsupportedOrigins(void)
{
    struct HdfDeviceIoClient client = {.device = &device, .priv = &driver_private};
    const enum HdfDeviceIoClientTransport origins[] = {
        HDF_DEVICE_IO_CLIENT_TRANSPORT_UNKNOWN, HDF_DEVICE_IO_CLIENT_TRANSPORT_KERNEL,
        (enum HdfDeviceIoClientTransport)999,
    };
    for (unsigned int index = 0; index < sizeof(origins) / sizeof(origins[0]); index++) {
        client.transport = origins[index];
        struct HdfEventDelivery *delivery = (void *)&driver_private;
        assert(HdfDeviceSendEventToClient(&client, 123, &payload) == HDF_ERR_NOT_SUPPORT);
        assert(HdfDeviceSendEventToClientTracked(&client, 123, &payload, &delivery) == HDF_ERR_NOT_SUPPORT);
        assert(delivery == NULL && sends == 0 && allocations == 0);
        assert(client.priv == &driver_private);
    }
}

static void InvalidParameters(void)
{
    struct HdfDeviceIoClient client = {0};
    struct HdfEventDelivery *delivery = (void *)&driver_private;
    assert(HdfDeviceSendEventToClient(NULL, 123, &payload) == HDF_ERR_INVALID_PARAM);
    assert(HdfDeviceSendEventToClient(&client, 123, &payload) == HDF_ERR_INVALID_PARAM);
    assert(HdfDeviceSendEventToClientTracked(NULL, 123, &payload, &delivery) == HDF_ERR_INVALID_PARAM);
    assert(delivery == NULL);
    assert(HdfDeviceSendEventToClientTracked(&client, 123, &payload, NULL) == HDF_ERR_INVALID_PARAM);
    assert(sends == 0 && allocations == 0);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    if (strcmp(argv[1], "kernel-success") == 0) {
        KernelSuccess();
    } else if (strcmp(argv[1], "kernel-failure") == 0) {
        KernelFailure();
    } else if (strcmp(argv[1], "vnode-success") == 0) {
        VnodeSuccess();
    } else if (strcmp(argv[1], "vnode-failure") == 0) {
        VnodeFailure();
    } else if (strcmp(argv[1], "allocation-failures") == 0) {
        AllocationFailures();
    } else if (strcmp(argv[1], "unsupported") == 0) {
        UnsupportedOrigins();
    } else if (strcmp(argv[1], "parameters") == 0) {
        InvalidParameters();
    } else {
        assert(!"unknown fixture case");
    }
    puts("PASS: actual HDF origin constructors and rejection; host fixtures; no kernel execution");
    return 0;
}
