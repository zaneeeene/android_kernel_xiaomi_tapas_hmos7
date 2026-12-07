# SPDX-License-Identifier: MIT
"""Inactive kevent source tests; pthread/receipt fixtures are not kernel proof."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / 'patches/hdf-kevent'
SOURCE = 'drivers/hdf/khdf/manager/src/hdf_kevent.c'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def added_source(patch, name):
    marker = 'diff --git a/' + name + ' b/' + name + '\n'
    chunk = patch.read_text().split(marker, 1)[1].split('\ndiff --git ', 1)[0]
    return ''.join(line[1:] + '\n' for line in chunk.splitlines()
                   if line.startswith('+') and not line.startswith('+++'))


FIXTURE = r'''
#ifndef KEVENT_HOST_FIXTURE_H
#define KEVENT_HOST_FIXTURE_H
#define _POSIX_C_SOURCE 200809L
#include "hdf_base.h"
#include "hdf_dlist.h"
#include "hdf_event_delivery.h"
#include "osal_sysevent.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static int loggedErrors;
static char lastError[256];
static void FixtureLogError(const char *format, ...) {
    va_list args;
    va_start(args, format);
    vsnprintf(lastError, sizeof(lastError), format, args);
    va_end(args);
    loggedErrors++;
}
#define HDF_LOGE(...) FixtureLogError(__VA_ARGS__)
#define HDF_LOGI(...) ((void)0)
#define HDF_INIT(entry) static void *fixture_entry __attribute__((unused)) = &(entry)
#define HZ 1000UL
#define min_t(type, a, b) ((type)(a) < (type)(b) ? (type)(a) : (type)(b))
#define max_t(type, a, b) ((type)(a) > (type)(b) ? (type)(a) : (type)(b))
#define time_after_eq(a, b) ((long)((a) - (b)) >= 0)
static unsigned long fixture_jiffies(void) {
    struct timespec t;
    assert(!clock_gettime(CLOCK_MONOTONIC, &t));
    return (unsigned long)t.tv_sec * 1000UL + (unsigned long)t.tv_nsec / 1000000UL;
}
#define jiffies fixture_jiffies()
#define msecs_to_jiffies(ms) (ms)
static void nap(unsigned long ms) {
    struct timespec t = {(time_t)(ms / 1000), (long)(ms % 1000) * 1000000};
    nanosleep(&t, NULL);
}
struct mutex {
    pthread_mutex_t native;
};
#define DEFINE_MUTEX(name) struct mutex name = {PTHREAD_MUTEX_INITIALIZER}
static void mutex_lock(struct mutex *m) {
    assert(!pthread_mutex_lock(&m->native));
}
static void mutex_unlock(struct mutex *m) {
    assert(!pthread_mutex_unlock(&m->native));
}
static _Atomic int allocations, live, failAt;
static void *OsalMemCalloc(size_t size) {
    int n = atomic_fetch_add(&allocations, 1) + 1;
    if (n == atomic_load(&failAt)) {
        return NULL;
    }
    void *p = calloc(1, size);
    if (p) {
        atomic_fetch_add(&live, 1);
    }
    return p;
}
static void OsalMemFree(void *p) {
    if (p) {
        atomic_fetch_sub(&live, 1);
        free(p);
    }
}
struct OsalMutex {
    struct mutex *real;
};
static _Thread_local int osalHeld;
static int OsalMutexInit(struct OsalMutex *m) {
    m->real = OsalMemCalloc(sizeof(*m->real));
    if (!m->real) {
        return HDF_ERR_MALLOC_FAIL;
    }
    assert(!pthread_mutex_init(&m->real->native, NULL));
    return 0;
}
static void OsalMutexDestroy(struct OsalMutex *m) {
    assert(!pthread_mutex_destroy(&m->real->native));
    OsalMemFree(m->real);
    m->real = NULL;
}
static void OsalMutexLock(struct OsalMutex *m) {
    mutex_lock(m->real);
    osalHeld++;
}
static void OsalMutexUnlock(struct OsalMutex *m) {
    osalHeld--;
    mutex_unlock(m->real);
}
struct kref {
    _Atomic unsigned refs;
};
static void kref_init(struct kref *r) {
    atomic_init(&r->refs, 1);
}
static void kref_get(struct kref *r) {
    assert(atomic_fetch_add(&r->refs, 1) > 0);
}
static void kref_put(struct kref *r, void (*release)(struct kref *)) {
    if (atomic_fetch_sub(&r->refs, 1) == 1) {
        release(r);
    }
}
struct completion {
    _Atomic unsigned done;
};
static _Atomic int waitCalls;
static void (*waitHook)(void);
static void init_completion(struct completion *c) {
    atomic_init(&c->done, 0);
}
static void complete(struct completion *c) {
    atomic_fetch_add(&c->done, 1);
}
static unsigned long wait_for_completion_timeout(struct completion *c, unsigned long ticks) {
    assert(!osalHeld);
    atomic_fetch_add(&waitCalls, 1);
    if (waitHook) {
        waitHook();
    }
    unsigned long until = jiffies + ticks;
    do {
        if (atomic_load(&c->done)) {
            return 1;
        }
        nap(1);
    } while (!time_after_eq(jiffies, until));
    return 0;
}
struct notifier_block {
    int32_t (*notifier_call)(struct notifier_block *, unsigned long, void *);
    struct notifier_block *next;
};
#define rcu_dereference_raw(value) (value)
#define trace_notifier_run(callback) ((void)(callback))
#define NOTIFY_DONE 0
#define NOTIFY_OK 1
#define NOTIFY_STOP_MASK 0x8000
static int notifier_from_errno(int err) {
    return err ? NOTIFY_STOP_MASK | (NOTIFY_OK - err) : NOTIFY_OK;
}
#define PM_SUSPEND_PREPARE 1
#define PM_POST_SUSPEND 2
static int register_pm_notifier(struct notifier_block *nb) {
    (void)nb;
    return 0;
}
static void unregister_pm_notifier(struct notifier_block *nb) {
    (void)nb;
}
#define FB_EVENT_BLANK 9
#define FB_BLANK_UNBLANK 0
struct fb_event {
    void *data;
};
static int fb_register_client(struct notifier_block *nb) {
    (void)nb;
    return 0;
}
static void fb_unregister_client(struct notifier_block *nb) {
    (void)nb;
}
#define POWER_STATE_SUSPEND 0
#define POWER_STATE_DOZE_SUSPEND 1
#define POWER_STATE_RESUME 2
#define POWER_STATE_DOZE_RESUME 3
#define POWER_STATE_MAX 4
_Static_assert(sizeof(struct HdfSysEvent) == 24, "wire object");
struct HdfSBuf {
    size_t size, read;
    unsigned char data[128];
};
static int writeFail;
static struct HdfSBuf *HdfSbufObtain(size_t size) {
    (void)size;
    return OsalMemCalloc(sizeof(struct HdfSBuf));
}
static void HdfSbufRecycle(struct HdfSBuf *b) {
    OsalMemFree(b);
}
static bool HdfSbufWriteBuffer(struct HdfSBuf *b, const void *data, size_t size) {
    if (writeFail == 1) {
        return false;
    }
    uint32_t n = (uint32_t)size;
    memcpy(b->data, &n, 4);
    memcpy(b->data + 4, data, size);
    b->size = 4 + size;
    return true;
}
static bool HdfSbufWriteString(struct HdfSBuf *b, const char *s) {
    if (writeFail == 2) {
        return false;
    }
    assert(!s);
    memset(b->data + b->size, 0, 4);
    b->size += 4;
    return true;
}
static bool HdfSbufReadUint64(struct HdfSBuf *b, uint64_t *out) {
    if (b->read + 8 > b->size) {
        return false;
    }
    memcpy(out, b->data + b->read, 8);
    b->read += 8;
    return true;
}
static size_t HdfSbufGetDataSize(const struct HdfSBuf *b) {
    return b->size;
}
struct HdfDeviceIoClient;
struct HdfDeviceObject {
    void *priv;
    struct IDeviceIoService *service;
};
struct IDeviceIoService {
    int32_t (*Open)(struct HdfDeviceIoClient *);
    int32_t (*Dispatch)(struct HdfDeviceIoClient *, int, struct HdfSBuf *, struct HdfSBuf *);
    void (*Release)(struct HdfDeviceIoClient *);
};
/* The actual patched client enum and struct are injected from its header.
 * Receipt fixture controls live in independent side tables, not ABI fields. */
#include "hdf_client_layout.h"
static struct HdfDeviceIoClient clients[4];
static bool clientListening[4];
static int clientSendErrors[4];
static unsigned FixtureClientIndex(const struct HdfDeviceIoClient *client) {
    for (unsigned i = 0; i < 4; i++) {
        if (client == &clients[i]) {
            return i;
        }
    }
    assert(false);
    return 0;
}
struct HdfDriverEntry {
    int moduleVersion;
    const char *moduleName;
    int32_t (*Bind)(struct HdfDeviceObject *);
    int32_t (*Init)(struct HdfDeviceObject *);
    void (*Release)(struct HdfDeviceObject *);
};
struct IDevmgrService {
    int (*PowerStateChange)(struct IDevmgrService *, uint32_t);
};
struct DevmgrServiceClnt {
    struct IDevmgrService *devMgrSvcIf;
};
static int kernelCalls[4], kernelFail, kernelResumeFail, kernelDisplayResumeFail;
static int PowerChange(struct IDevmgrService *self, uint32_t state) {
    (void)self;
    assert(state < 4);
    kernelCalls[state]++;
    return (kernelFail && state == POWER_STATE_SUSPEND) ||
                   (kernelResumeFail && state == POWER_STATE_RESUME) ||
                   (kernelDisplayResumeFail && state == POWER_STATE_DOZE_RESUME)
               ? HDF_FAILURE
               : 0;
}
static struct IDevmgrService powerService = {PowerChange};
static struct DevmgrServiceClnt powerClient = {&powerService};
static struct DevmgrServiceClnt *DevmgrServiceClntGetInstance(void) {
    return &powerClient;
}
/* Limited receipt fixture. The real vnode epoch/queue implementation is tested
 * separately; these states drive the actual kevent logic deterministically. */
struct HdfEventDelivery {
    struct kref refs;
    _Atomic int state;
    int reason;
    struct HdfDeviceIoClient *client;
    uint64_t token, eventClass;
};
static struct HdfEventDelivery *events[4096];
static unsigned eventCount;
static pthread_mutex_t eventsLock = PTHREAD_MUTEX_INITIALIZER;
static _Atomic int sendCalls;
static void ReceiptFree(struct kref *r) {
    OsalMemFree(CONTAINER_OF(r, struct HdfEventDelivery, refs));
}
void HdfEventDeliveryPut(struct HdfEventDelivery *r) {
    if (r) {
        kref_put(&r->refs, ReceiptFree);
    }
}
int32_t HdfEventDeliveryQuery(const struct HdfEventDelivery *r, struct HdfEventDeliveryStatus *s) {
    s->state = atomic_load(&r->state);
    s->reason = r->reason;
    return 0;
}
int32_t HdfDeviceSendEventToClientTracked(const struct HdfDeviceIoClient *c, uint32_t id,
                                          const struct HdfSBuf *b, struct HdfEventDelivery **out) {
    atomic_fetch_add(&sendCalls, 1);
    assert(id == HDF_SYSEVENT);
    *out = NULL;
    if (clientSendErrors[FixtureClientIndex(c)]) {
        return clientSendErrors[FixtureClientIndex(c)];
    }
    if (!clientListening[FixtureClientIndex(c)]) {
        return HDF_DEV_ERR_NODATA;
    }
    struct HdfEventDelivery *r = OsalMemCalloc(sizeof(*r));
    if (!r) {
        return HDF_ERR_MALLOC_FAIL;
    }
    kref_init(&r->refs);
    kref_get(&r->refs);
    atomic_init(&r->state, HDF_EVENT_DELIVERY_QUEUED);
    struct HdfSysEvent event;
    assert(b->size >= 32);
    memcpy(&event, b->data + 4, 24);
    r->token = event.syncToken;
    r->eventClass = event.eventClass;
    r->client = (struct HdfDeviceIoClient *)c;
    pthread_mutex_lock(&eventsLock);
    assert(eventCount < 4096);
    events[eventCount++] = r;
    pthread_mutex_unlock(&eventsLock);
    *out = r;
    return 0;
}
#endif
'''

HARNESS = r'''
#include "fixture.h"
#include "hdf_kevent.c"
#include "host-notifier-chain.c"

static struct HdfDeviceObject device;
static struct HdfKeventModule *Module(void) {
    return device.priv;
}
static void Start(unsigned count) {
    assert(!HdfKeventDriverBind(&device));
    assert(!HdfKeventDriverInit(&device));
    for (unsigned i = 0; i < 4; i++) {
        clients[i].device = &device;
        clients[i].transport = HDF_DEVICE_IO_CLIENT_TRANSPORT_VNODE;
    }
    for (unsigned i = 0; i < count; i++) {
        clientListening[i] = true;
        assert(!HdfKeventDriverOpen(&clients[i]));
    }
}
static void End(void);
static void Origins(void) {
    Start(0);
    struct HdfDeviceIoClient rejected = {.device = &device, .priv = &device};
    int allocationsBefore = atomic_load(&allocations);
    int liveBefore = atomic_load(&live);
    unsigned refsBefore = atomic_load(&Module()->refs.refs);
    const enum HdfDeviceIoClientTransport origins[] = {
        HDF_DEVICE_IO_CLIENT_TRANSPORT_UNKNOWN,
        HDF_DEVICE_IO_CLIENT_TRANSPORT_KERNEL,
        (enum HdfDeviceIoClientTransport)99
    };
    for (unsigned i = 0; i < sizeof(origins) / sizeof(origins[0]); i++) {
        rejected.transport = origins[i];
        assert(HdfKeventDriverOpen(&rejected) == HDF_ERR_NOT_SUPPORT);
        assert(rejected.priv == &device);
        assert(!Module()->clientCount && DListIsEmpty(&Module()->clientList));
        assert(atomic_load(&allocations) == allocationsBefore);
        assert(atomic_load(&live) == liveBefore);
        assert(atomic_load(&Module()->refs.refs) == refsBefore);
    }
    /* Rejection precedes looking up even an absent module and cannot enroll it. */
    struct HdfDeviceObject stopped = {0};
    rejected.device = &stopped;
    rejected.transport = HDF_DEVICE_IO_CLIENT_TRANSPORT_KERNEL;
    assert(HdfKeventDriverOpen(&rejected) == HDF_ERR_NOT_SUPPORT);
    assert(atomic_load(&allocations) == allocationsBefore);
    End();
}
static void Drain(void) {
    pthread_mutex_lock(&eventsLock);
    for (unsigned i = 0; i < eventCount; i++) {
        HdfEventDeliveryPut(events[i]);
    }
    eventCount = 0;
    pthread_mutex_unlock(&eventsLock);
}
static void End(void) {
    for (unsigned i = 0; i < 4; i++) {
        if (clients[i].priv) {
            HdfKeventDriverClose(&clients[i]);
        }
    }
    HdfKeventDriverRelease(&device);
    Drain();
    assert(!atomic_load(&live));
}
static int Ack(struct HdfDeviceIoClient *c, uint64_t id) {
    struct HdfSBuf b = {.size = 8};
    memcpy(b.data, &id, 8);
    return HdfKeventIoServiceDispatch(c, 1, &b, NULL);
}
static struct HdfKeventWait *Pending(unsigned count) {
    struct HdfKeventModule *m = Module();
    struct HdfKeventWait *w = HdfKeventWaitAlloc();
    assert(w);
    assert(!HdfKeventNextId(&w->id));
    DListInsertTail(&w->listNode, &m->waitList);
    m->pendingWaitCount++;
    struct HdfSBuf *b = NULL;
    assert(!PrepareEvent(&b, 1, 0, NULL, w->id));
    for (unsigned i = 0; i < count; i++) {
        assert(!HdfKeventDeliver(clients[i].priv, b, w));
    }
    HdfSbufRecycle(b);
    w->addingRecipients = false;
    HdfKeventRefreshWait(w);
    return w;
}
static void Forget(struct HdfKeventWait *w) {
    DListRemove(&w->listNode);
    Module()->pendingWaitCount--;
    HdfKeventWaitFree(w);
}
static void Consume(void) {
    for (unsigned i = 0; i < eventCount; i++) {
        atomic_store(&events[i]->state, HDF_EVENT_DELIVERY_CONSUMED);
    }
}
static void AutoAck(void) {
    for (unsigned i = 0; i < eventCount; i++) {
        struct HdfEventDelivery *r = events[i];
        if (!r->token || !r->client->priv) {
            continue;
        }
        atomic_store(&r->state, HDF_EVENT_DELIVERY_CONSUMED);
        (void)Ack(r->client, r->token);
    }
}
static void CancelHook(void) {
    for (unsigned i = 0; i < eventCount; i++) {
        atomic_store(&events[i]->state, HDF_EVENT_DELIVERY_CANCELLED);
    }
}
static void Wire(void) {
    Start(1);
    struct HdfSBuf *b = NULL;
    uint64_t high = UINT64_C(0x8001000200030004);
    assert(!PrepareEvent(&b, high, UINT32_MAX, NULL, 7));
    assert(b->size == 32);
    uint32_t prefix;
    struct HdfSysEvent e;
    memcpy(&prefix, b->data, 4);
    memcpy(&e, b->data + 4, 24);
    assert(prefix == 24 && e.eventClass == high && e.eventid == UINT32_MAX && e.syncToken == 7 &&
           !e.reserved);
    for (unsigned i = 28; i < 32; i++) {
        assert(!b->data[i]);
    }
    HdfSbufRecycle(b);
    assert(!HdfSysEventSend(high, UINT32_MAX, NULL, false));
    assert(events[eventCount - 1]->eventClass == high);
    struct HdfSBuf bad = {.size = 16};
    assert(HdfKeventIoServiceDispatch(&clients[0], 1, &bad, NULL) == HDF_ERR_INVALID_PARAM);
    assert(HdfKeventIoServiceDispatch(&clients[0], 1, NULL, NULL) == HDF_ERR_INVALID_PARAM);
    assert(HdfKeventIoServiceDispatch(&clients[0], 99, NULL, NULL) == HDF_ERR_NOT_SUPPORT);
    End();
}
static void Membership(void) {
    Start(3);
    clientListening[2] = false;
    struct HdfKeventWait *w = Pending(3);
    assert(w->acceptedCount == 2 && w->pendingCount == 2 && !atomic_load(&w->comp.done));
    assert(Ack(&clients[0], w->id) == HDF_ERR_DEVICE_BUSY);
    assert(w->pendingCount == 2);
    Consume();
    assert(!Ack(&clients[0], w->id));
    assert(w->pendingCount == 1);
    struct HdfDeviceIoClient *shared = &clients[0];
    assert(Ack(shared, w->id) == HDF_ERR_INVALID_PARAM);
    assert(w->pendingCount == 1);
    assert(Ack(&clients[2], w->id) == HDF_ERR_INVALID_PARAM);
    assert(w->pendingCount == 1);
    assert(Ack(&clients[0], 0) == HDF_ERR_INVALID_PARAM);
    assert(!Ack(&clients[1], w->id));
    assert(!w->pendingCount && atomic_load(&w->comp.done));
    uint64_t old = w->id;
    Forget(w);
    assert(Ack(&clients[0], old) == HDF_ERR_INVALID_PARAM);
    w = Pending(2);
    assert(w->id > old);
    assert(Ack(&clients[0], old) == HDF_ERR_INVALID_PARAM);
    assert(w->pendingCount == 2);
    Forget(w);
    End();
}
static void Fanout(void) {
    Start(2);
    struct HdfKeventWait *w = HdfKeventWaitAlloc();
    assert(w);
    assert(!HdfKeventNextId(&w->id));
    DListInsertTail(&w->listNode, &Module()->waitList);
    Module()->pendingWaitCount++;
    struct HdfSBuf *b = NULL;
    assert(!PrepareEvent(&b, 1, 0, NULL, w->id));
    assert(!HdfKeventDeliver(clients[0].priv, b, w));
    Consume();
    assert(!Ack(&clients[0], w->id));
    assert(!w->pendingCount && !atomic_load(&w->comp.done));
    assert(!HdfKeventDeliver(clients[1].priv, b, w));
    assert(w->acceptedCount == 2 && w->pendingCount == 1);
    w->addingRecipients = false;
    HdfKeventRefreshWait(w);
    assert(!atomic_load(&w->comp.done));
    Consume();
    assert(!Ack(&clients[1], w->id));
    assert(atomic_load(&w->comp.done));
    HdfSbufRecycle(b);
    Forget(w);
    End();
}
static void Zero(void) {
    Start(1);
    clientListening[0] = false;
    int n = atomic_load(&waitCalls);
    assert(!HdfSysEventSend(1, 0, NULL, true));
    assert(atomic_load(&waitCalls) == n);
    assert(!Module()->pendingWaitCount);
    End();
}
static void Cancel(void) {
    Start(1);
    for (int reason = 1; reason <= 4; reason++) {
        struct HdfKeventWait *w = Pending(1);
        Consume();
        events[eventCount - 1]->reason = reason;
        atomic_store(&events[eventCount - 1]->state, HDF_EVENT_DELIVERY_CANCELLED);
        HdfKeventRefreshWait(w);
        assert(w->result ==
                   (reason == HDF_EVENT_CANCEL_OVERFLOW ? HDF_ERR_QUEUE_FULL : HDF_ERR_BAD_FD) &&
               !w->pendingCount);
        assert(Ack(&clients[0], w->id) == HDF_ERR_INVALID_PARAM);
        Forget(w);
        Drain();
    }
    struct HdfKeventWait *w = Pending(1);
    struct HdfKeventClient *identity = clients[0].priv;
    HdfKeventDriverClose(&clients[0]);
    assert(identity->closed);
    assert(w->result == HDF_ERR_BAD_FD && !w->pendingCount);
    assert(!clients[0].priv);
    Forget(w);
    End();
}
static void Multiple(void) {
    Start(2);
    struct HdfKeventWait *a = Pending(2), *b = Pending(2);
    Consume();
    assert(a->id != b->id);
    assert(!Ack(&clients[0], a->id));
    assert(a->pendingCount == 1 && b->pendingCount == 2);
    assert(!Ack(&clients[1], b->id));
    assert(a->pendingCount == 1 && b->pendingCount == 1);
    assert(!Ack(&clients[1], a->id));
    assert(!Ack(&clients[0], b->id));
    Forget(a);
    Forget(b);
    End();
}
static void FirstCancellation(void) {
    Start(2);
    struct HdfKeventWait *w = Pending(2);
    atomic_store(&events[0]->state, HDF_EVENT_DELIVERY_CANCELLED);
    HdfKeventRefreshWait(w);
    assert(w->result == HDF_ERR_IO && w->pendingCount == 1);
    HdfKeventDriverClose(&clients[1]);
    assert(w->result == HDF_ERR_IO && !w->pendingCount);
    Forget(w);
    End();
}
static void Errors(void) {
    Start(3);
    clientSendErrors[0] = HDF_ERR_IO;
    clientSendErrors[1] = HDF_ERR_MALLOC_FAIL;
    assert(HdfSysEventSend(1, 0, NULL, false) == HDF_ERR_IO);
    assert(HdfSysEventSend(1, 0, NULL, true) == HDF_ERR_IO);
    assert(!Module()->pendingWaitCount);
    End();
}
static void Oom(void) {
    Start(2);
    waitHook = AutoAck;
    for (int n = 1; n <= 8; n++) {
        int baseline = atomic_load(&live);
        atomic_store(&failAt, atomic_load(&allocations) + n);
        int ret = HdfSysEventSend(1, 0, NULL, true);
        assert(!ret || ret == HDF_ERR_MALLOC_FAIL);
        atomic_store(&failAt, 0);
        Drain();
        assert(atomic_load(&live) == baseline);
    }
    for (writeFail = 1; writeFail <= 2; writeFail++) {
        int baseline = atomic_load(&live);
        assert(HdfSysEventSend(1, 0, NULL, true) == HDF_ERR_IO);
        assert(atomic_load(&live) == baseline);
    }
    writeFail = 0;
    int baseline = atomic_load(&live);
    clients[2].device = &device;
    atomic_store(&failAt, atomic_load(&allocations) + 1);
    assert(HdfKeventDriverOpen(&clients[2]) == HDF_ERR_MALLOC_FAIL);
    atomic_store(&failAt, 0);
    assert(atomic_load(&live) == baseline);
    End();
    for (int n = 1; n <= 2; n++) {
        atomic_store(&failAt, atomic_load(&allocations) + n);
        assert(HdfKeventDriverBind(&device) == HDF_ERR_MALLOC_FAIL);
        assert(!atomic_load(&live));
        atomic_store(&failAt, 0);
    }
}
static void Exhaustion(void) {
    Start(1);
    waitHook = AutoAck;
    g_keventLastId = UINT64_MAX - 1;
    assert(!HdfSysEventSend(1, 0, NULL, true));
    assert(events[0]->token == UINT64_MAX);
    assert(HdfSysEventSend(1, 0, NULL, true) == HDF_ERR_OUT_OF_RANGE);
    End();
    Start(0);
    assert(HdfSysEventSend(1, 0, NULL, true) == HDF_ERR_OUT_OF_RANGE);
    End();
}
static void Limits(void) {
    Start(1);
    uint32_t saved = Module()->clientCount;
    Module()->clientCount = KEVENT_MAX_CLIENTS;
    clients[1].device = &device;
    assert(HdfKeventDriverOpen(&clients[1]) == HDF_ERR_DEVICE_BUSY);
    assert(!clients[1].priv);
    Module()->clientCount = saved;
    Module()->pendingWaitCount = KEVENT_MAX_PENDING_WAITS;
    assert(HdfSysEventSend(1, 0, NULL, true) == HDF_ERR_DEVICE_BUSY);
    Module()->pendingWaitCount = 0;
    End();
}
static void Notifier(void) {
    Start(1);
    waitHook = CancelHook;
    int ret = KeventPmNotifierFn(&Module()->keventPmNotifier, PM_SUSPEND_PREPARE, NULL);
    assert(ret & NOTIFY_STOP_MASK);
    assert(!kernelCalls[POWER_STATE_SUSPEND]);
    Drain();
    waitHook = AutoAck;
    ret = KeventPmNotifierFn(&Module()->keventPmNotifier, PM_SUSPEND_PREPARE, NULL);
    assert(ret == NOTIFY_OK && kernelCalls[POWER_STATE_SUSPEND] == 1);
    Drain();
    kernelFail = 1;
    ret = KeventPmNotifierFn(&Module()->keventPmNotifier, PM_SUSPEND_PREPARE, NULL);
    assert(ret & NOTIFY_STOP_MASK);
    assert(kernelCalls[POWER_STATE_RESUME] == 1);
    Drain();
    End();
}
static int followingPrepare, followingPost, failingPost, resumeFailureMode;
static void ArmResumeFailure(void) {
    if (resumeFailureMode == 1) {
        clientSendErrors[0] = HDF_ERR_IO;
    } else {
        kernelResumeFail = 1;
    }
}
static int32_t FollowingNotifier(struct notifier_block *nb, unsigned long action, void *unused) {
    (void)nb;
    (void)unused;
    if (action == PM_POST_SUSPEND) {
        followingPost++;
    } else if (action == PM_SUSPEND_PREPARE) {
        followingPrepare++;
    }
    return NOTIFY_OK;
}
static int32_t FailAfterPrepare(struct notifier_block *nb, unsigned long action, void *unused) {
    (void)nb;
    (void)unused;
    if (action == PM_SUSPEND_PREPARE) {
        ArmResumeFailure();
        return notifier_from_errno(-EBUSY);
    }
    failingPost++;
    return NOTIFY_OK;
}
static void PostChain(bool rollback, bool kernelFailure) {
    Start(1);
    waitHook = AutoAck;
    resumeFailureMode = kernelFailure ? 2 : 1;
    struct notifier_block failure = {.notifier_call = FailAfterPrepare};
    struct notifier_block following = {.notifier_call = FollowingNotifier,
                                       .next = rollback ? &failure : NULL};
    struct notifier_block *head = &Module()->keventPmNotifier;
    head->next = &following;
    int ret;
    if (rollback) {
        ret = notifier_call_chain_robust(&head, PM_SUSPEND_PREPARE, PM_POST_SUSPEND, NULL);
        assert(ret == notifier_from_errno(-EBUSY));
        assert(followingPrepare == 1 && kernelCalls[POWER_STATE_SUSPEND] == 1);
    } else {
        ArmResumeFailure();
        ret = notifier_call_chain(&head, PM_POST_SUSPEND, NULL, -1, NULL);
        assert(ret == NOTIFY_OK && !followingPrepare && !kernelCalls[POWER_STATE_SUSPEND]);
    }
    assert(followingPost == 1 && !failingPost);
    assert(kernelCalls[POWER_STATE_RESUME] == 1);
    assert(atomic_load(&sendCalls) == (rollback ? 2 : 1));
    assert(loggedErrors == 1);
    assert(strstr(lastError, kernelFailure ? "kernel resume failed, -1"
                                           : "userspace resume delivery failed, -17"));
    End();
}
static void DisplayResume(void) {
    Start(1);
    int blank = FB_BLANK_UNBLANK;
    struct fb_event event = {.data = &blank};
    clientSendErrors[0] = HDF_ERR_IO;
    int ret = KeventFbNotifierFn(&Module()->fbNotifier, FB_EVENT_BLANK, &event);
    assert(ret == NOTIFY_OK && kernelCalls[POWER_STATE_DOZE_RESUME] == 1 && loggedErrors == 1);
    clientSendErrors[0] = 0;
    kernelDisplayResumeFail = 1;
    ret = KeventFbNotifierFn(&Module()->fbNotifier, FB_EVENT_BLANK, &event);
    assert(ret == NOTIFY_OK && kernelCalls[POWER_STATE_DOZE_RESUME] == 2 && loggedErrors == 2);
    End();
}
static void *ThreadSend(void *unused) {
    (void)unused;
    return (void *)(intptr_t)HdfSysEventSend(1, 0, NULL, true);
}
static void Teardown(void) {
    Start(1);
    pthread_t t;
    assert(!pthread_create(&t, NULL, ThreadSend, NULL));
    for (unsigned i = 0;; i++) {
        assert(i < 1000);
        pthread_mutex_lock(&eventsLock);
        bool seen = eventCount > 0;
        pthread_mutex_unlock(&eventsLock);
        if (seen) {
            break;
        }
        nap(1);
    }
    HdfKeventDriverRelease(&device);
    assert(!g_keventModule && !device.priv);
    assert(clients[0].priv);
    void *result;
    assert(!pthread_join(t, &result));
    assert((intptr_t)result == HDF_DEV_ERR_OP);
    assert(HdfSysEventSend(1, 0, NULL, true) == HDF_DEV_ERR_OP);
    HdfKeventDriverClose(&clients[0]);
    Drain();
    assert(!atomic_load(&live));
}
static void Concurrent(void) {
    Start(2);
    pthread_t a, b;
    assert(!pthread_create(&a, NULL, ThreadSend, NULL));
    assert(!pthread_create(&b, NULL, ThreadSend, NULL));
    for (unsigned i = 0;; i++) {
        assert(i < 1000);
        pthread_mutex_lock(&eventsLock);
        bool seen = eventCount == 4;
        pthread_mutex_unlock(&eventsLock);
        if (seen) {
            break;
        }
        nap(1);
    }
    assert(events[0]->token != events[2]->token);
    for (unsigned i = 0; i < 4; i++) {
        atomic_store(&events[i]->state, HDF_EVENT_DELIVERY_CONSUMED);
        assert(!Ack(events[i]->client, events[i]->token));
    }
    void *result;
    assert(!pthread_join(a, &result) && !(intptr_t)result);
    assert(!pthread_join(b, &result) && !(intptr_t)result);
    assert(!Module()->pendingWaitCount);
    End();
}
static void Timeout(void) {
    Start(1);
    int ret = HdfSysEventSend(1, 0, NULL, true);
    assert(ret == HDF_ERR_TIMEOUT);
    assert(!Module()->pendingWaitCount);
    End();
}
int main(int argc, char **argv) {
    assert(argc == 2);
    if (!strcmp(argv[1], "origin")) {
        Origins();
    } else if (!strcmp(argv[1], "wire")) {
        Wire();
    } else if (!strcmp(argv[1], "membership")) {
        Membership();
    } else if (!strcmp(argv[1], "fanout")) {
        Fanout();
    } else if (!strcmp(argv[1], "zero")) {
        Zero();
    } else if (!strcmp(argv[1], "cancel")) {
        Cancel();
    } else if (!strcmp(argv[1], "multiple")) {
        Multiple();
    } else if (!strcmp(argv[1], "first-cancel")) {
        FirstCancellation();
    } else if (!strcmp(argv[1], "concurrent")) {
        Concurrent();
    } else if (!strcmp(argv[1], "errors")) {
        Errors();
    } else if (!strcmp(argv[1], "oom")) {
        Oom();
    } else if (!strcmp(argv[1], "exhaustion")) {
        Exhaustion();
    } else if (!strcmp(argv[1], "limits")) {
        Limits();
    } else if (!strcmp(argv[1], "notifier")) {
        Notifier();
    } else if (!strcmp(argv[1], "teardown")) {
        Teardown();
    } else if (!strcmp(argv[1], "post-user")) {
        PostChain(false, false);
    } else if (!strcmp(argv[1], "post-kernel")) {
        PostChain(false, true);
    } else if (!strcmp(argv[1], "rollback-user")) {
        PostChain(true, false);
    } else if (!strcmp(argv[1], "rollback-kernel")) {
        PostChain(true, true);
    } else if (!strcmp(argv[1], "display-resume")) {
        DisplayResume();
    } else if (!strcmp(argv[1], "timeout")) {
        Timeout();
    } else {
        assert(false);
    }
    puts(
        "PASS: actual patched kevent with limited host fixtures; kernel/device runtime unverified");
    return 0;
}
'''


class HdfKeventDeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((DIRECTORY / 'source-manifest.json').read_text())
        active = ROOT / cls.manifest['base_active_patch']
        if sha(active) != cls.manifest['base_active_patch_sha256']:
            raise AssertionError('Inactive kevent patch targets a different active HDF source')
        patch = DIRECTORY / cls.manifest['patch']
        if sha(patch) != cls.manifest['sha256']:
            raise AssertionError('Inactive kevent patch checksum mismatch')
        compiler = shlex.split(os.environ.get('CC', 'cc'))
        if not compiler or not shutil.which(compiler[0]):
            raise unittest.SkipTest('Host C compiler unavailable; no kernel/runtime claim')
        cls.temp = tempfile.TemporaryDirectory(prefix='hdf-kevent-delivery-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        # Materialize exact pristine HDF inputs for all three prerequisites.
        # The origin patch also changes the real device descriptor header.
        from test_hdf_stack import added_files
        for name, data in added_files(active.read_text()).items():
            output = cls.root / name
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(data)
        source = cls.root / SOURCE
        if sha(source) != cls.manifest['files'][0]['before_sha256']:
            raise AssertionError('Kevent base source checksum mismatch')
        vnode = cls.root / 'drivers/hdf/framework/core/adapter/vnode/src/hdf_vnode_adapter.c'
        for item in cls.manifest['prerequisite_patches']:
            prerequisite = ROOT / item['path']
            if sha(prerequisite) != item['sha256']:
                raise AssertionError('Tracked-vnode prerequisite patch checksum mismatch')
            subprocess.run(['git', 'apply', '--check', '--whitespace=error-all', str(prerequisite)],
                           cwd=cls.root, check=True, capture_output=True, text=True)
            subprocess.run(['git', 'apply', '--whitespace=error-all', str(prerequisite)],
                           cwd=cls.root, check=True, capture_output=True, text=True)
        if sha(vnode) != cls.manifest['vnode_after_prerequisites_sha256']:
            raise AssertionError('Tracked-vnode prerequisite source checksum mismatch')
        receipt_header = cls.root / cls.manifest['receipt_header']['path']
        if sha(receipt_header) != cls.manifest['receipt_header']['sha256']:
            raise AssertionError('Actual tracked-delivery declaration header mismatch')
        client_header = cls.root / cls.manifest['client_transport_header']['path']
        if sha(client_header) != cls.manifest['client_transport_header']['sha256']:
            raise AssertionError('Actual client-transport declaration header mismatch')
        from test_hdf_event_queue import declaration
        layout = declaration(client_header.read_text(), 'enum', 'HdfDeviceIoClientTransport')
        layout += declaration(client_header.read_text(), 'struct', 'HdfDeviceIoClient')
        (cls.root / 'hdf_client_layout.h').write_text(layout)
        subprocess.run(['git', 'apply', '--check', '--whitespace=error-all', str(patch)], cwd=cls.root,
                       check=True, capture_output=True, text=True)
        subprocess.run(['git', 'apply', '--whitespace=error-all', str(patch)], cwd=cls.root,
                       check=True, capture_output=True, text=True)
        if sha(source) != cls.manifest['files'][0]['after_sha256']:
            raise AssertionError('Kevent patched source checksum mismatch')
        (cls.root / 'hdf_kevent.c').write_text(source.read_text())
        chain = DIRECTORY / cls.manifest['notifier_host_source']['path']
        if sha(chain) != cls.manifest['notifier_host_source']['sha256']:
            raise AssertionError('Pinned ACK notifier-chain host excerpt mismatch')
        shutil.copyfile(chain, cls.root / 'host-notifier-chain.c')
        for name in ('hdf_base.h', 'hdf_dlist.h'):
            (cls.root / name).write_text(added_source(active, 'drivers/hdf/inner_api/utils/' + name))
        (cls.root / 'osal_sysevent.h').write_text(added_source(active, 'drivers/hdf/inner_api/utils/osal_sysevent.h'))
        (cls.root / 'hdf_event_delivery.h').write_text(receipt_header.read_text())
        (cls.root / 'hdf_types.h').write_text('#include <stdint.h>\n#include <stdbool.h>\n#include <stddef.h>\n')
        (cls.root / 'fixture.h').write_text(FIXTURE)
        headers = ['linux/completion.h', 'linux/errno.h', 'linux/jiffies.h', 'linux/kref.h', 'linux/minmax.h', 'linux/mutex.h',
                   'linux/notifier.h', 'linux/suspend.h', 'linux/fb.h', 'devmgr_service_clnt.h',
                   'hdf_device_desc.h', 'hdf_core_log.h', 'hdf_power_state.h', 'hdf_sbuf.h',
                   'osal_mem.h', 'osal_mutex.h']
        for name in headers:
            path = cls.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text('#include_next <linux/errno.h>\n' if name == 'linux/errno.h'
                            else '#include "fixture.h"\n')
        (cls.root / 'harness.c').write_text(HARNESS)
        cls.exe = cls.root / 'host-kevent'
        command = compiler + ['-std=gnu11', '-pthread', '-Wall', '-Wextra', '-Werror', '-Wmisleading-indentation',
                              '-DCONFIG_HDF_KEVENT_FB=1', '-I' + str(cls.root),
                              str(cls.root / 'harness.c'), '-o', str(cls.exe)]
        built = subprocess.run(command, capture_output=True, text=True, timeout=60)
        if built.returncode:
            raise AssertionError('Actual patched kevent host compile failed:\n' + built.stderr)

    def run_case(self, case):
        result = subprocess.run([str(self.exe), case], capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('kernel/device runtime unverified', result.stdout)

    def test_inactive_receipts_do_not_claim_kernel_or_runtime_verification(self):
        self.assertFalse(self.manifest['active_series_modified'])
        for field in ('kernel_compile_verified', 'kernel_runtime_verified', 'harmonyos7_abi_verified',
                      'physical_runtime_verified'):
            self.assertFalse(self.manifest[field])
        self.assertNotIn(self.manifest['patch'], (ROOT / 'patches/linux-6.18/series.json').read_text())
        self.assertIn('bool "HDF kernel core', added_source(ROOT / self.manifest['base_active_patch'],
                                                          'drivers/hdf/Kconfig'))

    def test_only_real_vnode_origin_is_enrolled_before_any_module_reference_or_allocation(self): self.run_case('origin')
    def test_exact_raw_u64_ack_24_byte_object_32_byte_sbuf_and_full_event_class(self): self.run_case('wire')
    def test_once_per_accepted_open_shared_description_nonrecipient_and_expired_ids(self): self.run_case('membership')
    def test_no_completion_before_fanout_is_sealed(self): self.run_case('fanout')
    def test_zero_actual_recipients_do_not_wait(self): self.run_case('zero')
    def test_consumed_stop_exit_overflow_and_close_cancel_instead_of_ack(self): self.run_case('cancel')
    def test_multiple_outstanding_waits_keep_independent_recipient_sets(self): self.run_case('multiple')
    def test_two_concurrent_direct_senders_complete_independent_real_waits(self): self.run_case('concurrent')
    def test_first_cancellation_error_survives_later_close_error(self): self.run_case('first-cancel')
    def test_first_delivery_error_is_not_overwritten_by_later_success(self): self.run_case('errors')
    def test_allocation_and_serialization_failures_release_all_owned_objects(self): self.run_case('oom')
    def test_nonzero_ids_exhaust_without_reuse_across_service_rebind(self): self.run_case('exhaustion')
    def test_pending_wait_and_open_caps_bound_sender_receipt_ownership(self): self.run_case('limits')
    def test_prepare_failure_vetoes_and_partial_kernel_prepare_unwinds(self): self.run_case('notifier')
    def test_post_delivery_failure_logs_and_runs_following_resume_notifier(self): self.run_case('post-user')
    def test_post_kernel_failure_logs_and_runs_following_resume_notifier(self): self.run_case('post-kernel')
    def test_robust_rollback_delivery_failure_does_not_skip_following_cleanup(self): self.run_case('rollback-user')
    def test_robust_rollback_kernel_failure_does_not_skip_following_cleanup(self): self.run_case('rollback-kernel')
    def test_optional_display_resume_errors_are_logged_without_stopping_chain(self): self.run_case('display-resume')
    def test_direct_send_and_open_refs_survive_module_service_teardown(self): self.run_case('teardown')
    def test_real_timeout_removes_wait_and_releases_recipient_refs(self): self.run_case('timeout')


if __name__ == '__main__':
    unittest.main()
