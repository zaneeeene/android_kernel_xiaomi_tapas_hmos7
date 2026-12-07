/* SPDX-License-Identifier: MIT
 * HOST FIXTURES ONLY. Exact patched functions/header are injected by Python.
 * pthread locks/refcounts, SBuf/user copies and allocation are host fixtures.
 * No kernel, device, VM, PM operation or proprietary product runtime executes.
 */
#define _GNU_SOURCE
#include <assert.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "hdf_dlist.h"
#include "hdf_event_delivery.h"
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
typedef struct { pthread_mutex_t native; } spinlock_t;
typedef struct { atomic_uint value; } refcount_t;
static _Thread_local unsigned int metadata_depth, epoch_depth;
static atomic_int frames, buffers, clients, mutexes, epochs, receipts, peak_frames;
static atomic_int fail_kind, fail_clone, fail_from, fail_to;
enum { KIND_FRAME=1, KIND_CLIENT, KIND_EPOCH, KIND_RECEIPT };
static void refcount_set(refcount_t *refs, unsigned int value) { atomic_init(&refs->value, value); }
static void refcount_inc(refcount_t *refs)
{ unsigned int old=atomic_fetch_add(&refs->value,1); assert(old>0 && old<UINT_MAX); }
static bool refcount_dec_and_test(refcount_t *refs)
{ unsigned int old=atomic_fetch_sub(&refs->value,1); assert(old>0); return old==1; }
static void spin_lock_init(spinlock_t *lock) { assert(pthread_mutex_init(&lock->native,NULL)==0); }
static void fixture_spin_lock(spinlock_t *lock)
{ assert(pthread_mutex_lock(&lock->native)==0); ++epoch_depth; }
static void fixture_spin_unlock(spinlock_t *lock)
{ assert(epoch_depth>0); --epoch_depth; assert(pthread_mutex_unlock(&lock->native)==0); }
#define spin_lock_irqsave(lock, flags) do { (flags)=0; fixture_spin_lock(lock); } while(0)
#define spin_unlock_irqrestore(lock, flags) do { (void)(flags); fixture_spin_unlock(lock); } while(0)
/* IMPORTED_LAYOUTS */
_Static_assert(HDF_EVENT_DELIVERY_QUEUED==0 && HDF_EVENT_DELIVERY_CONSUMED==1 &&
               HDF_EVENT_DELIVERY_CANCELLED==2,"state IDs");
_Static_assert(HDF_EVENT_CANCEL_NONE==0 && HDF_EVENT_CANCEL_STOP==1 && HDF_EVENT_CANCEL_EXIT==2 &&
               HDF_EVENT_CANCEL_CLOSE==3 && HDF_EVENT_CANCEL_OVERFLOW==4,"reason IDs");
static pthread_mutex_t gate_mutex=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_condition=PTHREAD_COND_INITIALIZER;
static bool gate_reached, gate_release;
enum { HOOK_NONE, HOOK_CLONE, HOOK_PAYLOAD, HOOK_DESCRIPTOR, HOOK_FREE };
static atomic_int hook;
static void pause_hook(int point)
{
    int expected=point;
    if(!atomic_compare_exchange_strong(&hook,&expected,HOOK_NONE)) return;
    assert(pthread_mutex_lock(&gate_mutex)==0); gate_reached=true;
    assert(pthread_cond_broadcast(&gate_condition)==0);
    while(!gate_release) assert(pthread_cond_wait(&gate_condition,&gate_mutex)==0);
    assert(pthread_mutex_unlock(&gate_mutex)==0);
}
static void arm_hook(int point)
{ gate_reached=false; gate_release=false; atomic_store(&hook,point); }
static void await_hook(void)
{
    struct timespec until;
    assert(clock_gettime(CLOCK_REALTIME,&until)==0); until.tv_sec+=5;
    assert(pthread_mutex_lock(&gate_mutex)==0);
    while(!gate_reached) assert(pthread_cond_timedwait(&gate_condition,&gate_mutex,&until)==0);
    assert(pthread_mutex_unlock(&gate_mutex)==0);
}
static void release_hook(void)
{
    assert(pthread_mutex_lock(&gate_mutex)==0); gate_release=true;
    assert(pthread_cond_broadcast(&gate_condition)==0);
    assert(pthread_mutex_unlock(&gate_mutex)==0);
}
static int OsalMutexInit(struct OsalMutex *mutex)
{
    assert(metadata_depth==0 && epoch_depth==0); mutex->queue=0;
    assert(pthread_mutex_init(&mutex->native,NULL)==0); atomic_fetch_add(&mutexes,1); return 0;
}
static void OsalMutexLock(struct OsalMutex *mutex)
{ assert(epoch_depth==0); assert(pthread_mutex_lock(&mutex->native)==0); if(mutex->queue) ++metadata_depth; }
static void OsalMutexUnlock(struct OsalMutex *mutex)
{ if(mutex->queue) {assert(metadata_depth>0); --metadata_depth;} assert(pthread_mutex_unlock(&mutex->native)==0); }
static void OsalMutexDestroy(struct OsalMutex *mutex)
{ assert(metadata_depth==0 && epoch_depth==0); assert(pthread_mutex_destroy(&mutex->native)==0); atomic_fetch_sub(&mutexes,1); }
struct allocation { int kind; max_align_t alignment; };
static void *memory(size_t size, int kind)
{
    struct allocation *allocation; int expected=kind;
    assert(metadata_depth==0 && epoch_depth==0);
    if(atomic_compare_exchange_strong(&fail_kind,&expected,0)) return NULL;
    allocation=calloc(1,sizeof(*allocation)+size); assert(allocation); allocation->kind=kind;
    if(kind==KIND_CLIENT) atomic_fetch_add(&clients,1);
    else if(kind==KIND_EPOCH) atomic_fetch_add(&epochs,1);
    else if(kind==KIND_RECEIPT) atomic_fetch_add(&receipts,1);
    else {
        int current=atomic_fetch_add(&frames,1)+1, peak=atomic_load(&peak_frames);
        while(peak<current && !atomic_compare_exchange_weak(&peak_frames,&peak,current)) {}
        assert(current<=EVENT_QUEUE_MAX);
    }
    return allocation+1;
}
static void *OsalMemAlloc(size_t size)
{ assert(size==sizeof(struct HdfVnodeOwnedEvent)); return memory(size,KIND_FRAME); }
static void *OsalMemCalloc(size_t size)
{
    int kind;
    if(size==sizeof(struct HdfVNodeAdapterClient)) kind=KIND_CLIENT;
    else if(size==sizeof(struct HdfEventDeliveryEpoch)) kind=KIND_EPOCH;
    else {assert(size==sizeof(struct HdfEventDelivery)); kind=KIND_RECEIPT;}
    return memory(size,kind);
}
static void OsalMemFree(void *pointer)
{
    struct allocation *allocation;
    if(!pointer) return;
    assert(metadata_depth==0 && epoch_depth==0); allocation=(struct allocation *)pointer-1;
    if(allocation->kind==KIND_CLIENT) atomic_fetch_sub(&clients,1);
    else if(allocation->kind==KIND_EPOCH) {
        struct HdfEventDeliveryEpoch *epoch=pointer;
        assert(pthread_mutex_destroy(&epoch->lock.native)==0); atomic_fetch_sub(&epochs,1);
    } else if(allocation->kind==KIND_RECEIPT) atomic_fetch_sub(&receipts,1);
    else {pause_hook(HOOK_FREE); atomic_fetch_sub(&frames,1);}
    free(allocation);
}
static size_t HdfSbufGetDataSize(const struct HdfSBuf *sbuf) {return sbuf?sbuf->length:0;}
static size_t HdfSbufGetCapacity(const struct HdfSBuf *sbuf) {return sbuf?sbuf->capacity:0;}
static const void *HdfSbufGetData(const struct HdfSBuf *sbuf) {return sbuf->bytes;}
static struct HdfSBuf *HdfSbufCopy(const struct HdfSBuf *sbuf)
{
    struct HdfSBuf *copy; assert(metadata_depth==0 && epoch_depth==0); pause_hook(HOOK_CLONE);
    if(atomic_exchange(&fail_clone,0)) return NULL;
    copy=malloc(sizeof(*copy)); assert(copy && sbuf->length<=sizeof(copy->bytes)); *copy=*sbuf;
    atomic_fetch_add(&buffers,1); return copy;
}
static void HdfSbufRecycle(struct HdfSBuf *sbuf)
{assert(metadata_depth==0 && epoch_depth==0); atomic_fetch_sub(&buffers,1); free(sbuf);}
static int CopyFromUser(void *target,const void *source,size_t count)
{
    assert(metadata_depth==0 && epoch_depth==0);
    if(atomic_exchange(&fail_from,0)) return 1;
    memcpy(target,source,count); return 0;
}
static int CopyToUser(void *target,const void *source,size_t count)
{
    int point=count==sizeof(struct HdfWriteReadBuf)?HOOK_DESCRIPTOR:HOOK_PAYLOAD, expected=point;
    assert(metadata_depth==0 && epoch_depth==0); pause_hook(point);
    if(atomic_compare_exchange_strong(&fail_to,&expected,0)) return 1;
    memcpy(target,source,count); return 0;
}
static void init_waitqueue_head(wait_queue_head_t *wait) {*wait=0;}
static void wake_up_interruptible(wait_queue_head_t *wait) {(void)wait;}
static void poll_wait(struct file *file,wait_queue_head_t *wait,poll_table *table)
{(void)file; (void)wait; (void)table;}
static void *OsalGetFilePriv(struct file *file) {return file->private_data;}
/* IMPORTED_FUNCTIONS */
static struct HdfDeviceObject device;
static struct HdfVNodeAdapter adapter;
static struct HdfSBuf data={.length=8,.capacity=32,.bytes={1,2,3,4,5,6,7,8}};
static struct HdfVNodeAdapterClient *client_new(void)
{
    struct HdfVNodeAdapterClient *client=HdfNewVNodeAdapterClient(&adapter); assert(client);
    client->mutex.queue=1; HdfVNodeAdapterClientStartListening(client); return client;
}
static void begin(void)
{assert(OsalMutexInit(&adapter.mutex)==0); DListHeadInit(&adapter.clientList); adapter.ioService.target=&device;}
static void end(void)
{
    assert(DListIsEmpty(&adapter.clientList)); OsalMutexDestroy(&adapter.mutex);
    assert(atomic_load(&frames)==0 && atomic_load(&buffers)==0 && atomic_load(&clients)==0 &&
           atomic_load(&mutexes)==0 && atomic_load(&epochs)==0 && atomic_load(&receipts)==0);
}
static struct HdfEventDelivery *tracked(struct HdfVNodeAdapterClient *client,unsigned int id)
{
    struct HdfEventDelivery *delivery=NULL;
    assert(HdfDeviceSendEventToClientTracked(&client->ioServiceClient,id,&data,&delivery)==0 && delivery);
    return delivery;
}
static void status_is(struct HdfEventDelivery *delivery,enum HdfEventDeliveryState state,
                      enum HdfEventDeliveryCancelReason reason)
{
    struct HdfEventDeliveryStatus status;
    assert(HdfEventDeliveryQuery(delivery,&status)==0); assert(status.state==state && status.reason==reason);
}
struct read_job {struct HdfVNodeAdapterClient *client; struct HdfWriteReadBuf wire; unsigned char bytes[32]; int result;};
static void read_init(struct read_job *job,struct HdfVNodeAdapterClient *client,uint32_t size)
{
    memset(job,0,sizeof(*job)); job->client=client; memset(job->bytes,0xa5,sizeof(job->bytes));
    job->wire.readSize=size; job->wire.readBuffer=(uintptr_t)job->bytes; job->wire.cmdCode=-123;
}
static void *read_thread(void *opaque)
{struct read_job *job=opaque; job->result=HdfVNodeAdapterReadDevEvent(job->client,(uintptr_t)&job->wire); return NULL;}
static int read_event(struct HdfVNodeAdapterClient *client)
{struct read_job job; read_init(&job,client,32); read_thread(&job); assert(job.result==0); return job.wire.cmdCode;}
struct send_job {struct HdfVNodeAdapterClient *client; struct HdfEventDelivery *delivery; int result;};
static void *send_thread(void *opaque)
{
    struct send_job *job=opaque;
    job->result=HdfDeviceSendEventToClientTracked(&job->client->ioServiceClient,71,&data,&job->delivery); return NULL;
}
static void spawn(pthread_t *thread,void *(*entry)(void *),void *argument)
{assert(pthread_create(thread,NULL,entry,argument)==0);}
static void join(pthread_t thread) {assert(pthread_join(thread,NULL)==0);}
static void states(void)
{
    struct HdfVNodeAdapterClient *client=client_new(); assert(client->deliveryEpoch==NULL);
    struct HdfEventDelivery *delivery=tracked(client,11);
    assert(atomic_load(&epochs)==1 && atomic_load(&receipts)==1);
    status_is(delivery,HDF_EVENT_DELIVERY_QUEUED,HDF_EVENT_CANCEL_NONE);
    assert(read_event(client)==11); status_is(delivery,HDF_EVENT_DELIVERY_CONSUMED,HDF_EVENT_CANCEL_NONE);
    HdfDestoryVNodeAdapterClient(client);
    assert(atomic_load(&clients)==0 && atomic_load(&frames)==0);
    status_is(delivery,HDF_EVENT_DELIVERY_CANCELLED,HDF_EVENT_CANCEL_CLOSE);
    HdfEventDeliveryPut(delivery);
}
static void copy_errors(void)
{
    struct HdfVNodeAdapterClient *client=client_new(); struct read_job job; struct HdfWriteReadBuf expected;
    struct HdfEventDelivery *delivery=tracked(client,21);
    read_init(&job,client,1); memcpy(&expected,&job.wire,sizeof(expected)); expected.readSize=8; read_thread(&job);
    assert(job.result==HDF_DEV_ERR_NORANGE && memcmp(&job.wire,&expected,sizeof(expected))==0);
    for(size_t at=0;at<sizeof(job.bytes);++at) assert(job.bytes[at]==0xa5);
    status_is(delivery,HDF_EVENT_DELIVERY_QUEUED,HDF_EVENT_CANCEL_NONE);
    for(int point=HOOK_PAYLOAD;point<=HOOK_DESCRIPTOR;++point) {
        read_init(&job,client,32); atomic_store(&fail_to,point); read_thread(&job); assert(job.result==HDF_ERR_IO);
        status_is(delivery,HDF_EVENT_DELIVERY_QUEUED,HDF_EVENT_CANCEL_NONE);
    }
    atomic_store(&fail_from,1); read_init(&job,client,32); read_thread(&job); assert(job.result==HDF_FAILURE);
    status_is(delivery,HDF_EVENT_DELIVERY_QUEUED,HDF_EVENT_CANCEL_NONE);
    assert(read_event(client)==21); status_is(delivery,HDF_EVENT_DELIVERY_CONSUMED,HDF_EVENT_CANCEL_NONE);
    HdfEventDeliveryPut(delivery); HdfDestoryVNodeAdapterClient(client);
}
static void cancellation(bool consumed)
{
    for(int reason=HDF_EVENT_CANCEL_STOP;reason<=HDF_EVENT_CANCEL_CLOSE;++reason) {
        struct HdfVNodeAdapterClient *client=client_new(); struct HdfEventDelivery *old=tracked(client,31), *fresh;
        if(consumed) {assert(read_event(client)==31); status_is(old,HDF_EVENT_DELIVERY_CONSUMED,HDF_EVENT_CANCEL_NONE);}
        if(reason==HDF_EVENT_CANCEL_CLOSE) {
            HdfDestoryVNodeAdapterClient(client);
        } else {
            if(reason==HDF_EVENT_CANCEL_STOP) HdfVNodeAdapterClientStopListening(client);
            else HdfVNodeAdapterClientExitListening(client);
            status_is(old,HDF_EVENT_DELIVERY_CANCELLED,(enum HdfEventDeliveryCancelReason)reason);
            HdfVNodeAdapterClientStartListening(client); fresh=tracked(client,32);
            assert(fresh->epoch!=old->epoch);
            status_is(old,HDF_EVENT_DELIVERY_CANCELLED,(enum HdfEventDeliveryCancelReason)reason);
            assert(read_event(client)==32); HdfEventDeliveryPut(fresh); HdfDestoryVNodeAdapterClient(client);
        }
        status_is(old,HDF_EVENT_DELIVERY_CANCELLED,(enum HdfEventDeliveryCancelReason)reason);
        HdfEventDeliveryPut(old);
    }
}
static void overflow(void)
{
    struct HdfVNodeAdapterClient *client=client_new(); struct HdfEventDelivery *delivery=tracked(client,41);
    struct HdfEventDelivery *survivor=tracked(client,42);
    for(int i=0;i<EVENT_QUEUE_MAX-2;++i) assert(HdfDeviceSendEventToClient(&client->ioServiceClient,43,&data)==0);
    assert(HdfDeviceSendEventToClient(&client->ioServiceClient,44,&data)==0);
    assert(client->eventCount==EVENT_QUEUE_MAX && atomic_load(&peak_frames)==EVENT_QUEUE_MAX);
    status_is(delivery,HDF_EVENT_DELIVERY_CANCELLED,HDF_EVENT_CANCEL_OVERFLOW);
    status_is(survivor,HDF_EVENT_DELIVERY_QUEUED,HDF_EVENT_CANCEL_NONE);
    HdfVNodeAdapterClientStopListening(client);
    status_is(survivor,HDF_EVENT_DELIVERY_CANCELLED,HDF_EVENT_CANCEL_STOP);
    status_is(delivery,HDF_EVENT_DELIVERY_CANCELLED,HDF_EVENT_CANCEL_OVERFLOW);
    HdfVNodeAdapterClientExitListening(client); HdfDestoryVNodeAdapterClient(client);
    status_is(delivery,HDF_EVENT_DELIVERY_CANCELLED,HDF_EVENT_CANCEL_OVERFLOW); HdfEventDeliveryPut(delivery);
    HdfEventDeliveryPut(survivor);
}
static void producer_cancellation(void)
{
    for(int existing=0;existing<=1;++existing) {
        struct HdfVNodeAdapterClient *client=client_new(); struct send_job job={.client=client}; pthread_t producer;
        if(existing) {
            struct HdfEventDelivery *previous=tracked(client,70);
            assert(read_event(client)==70); HdfEventDeliveryPut(previous);
            assert(atomic_load(&epochs)==1 && atomic_load(&receipts)==0);
        }
        arm_hook(HOOK_CLONE); spawn(&producer,send_thread,&job); await_hook();
        assert(client->eventCount==1 && client->eventQueueSize==0);
        HdfVNodeAdapterClientStopListening(client); HdfVNodeAdapterClientStartListening(client);
        release_hook(); join(producer); assert(job.result==HDF_DEV_ERR_NODATA && job.delivery==NULL);
        assert(client->eventCount==0 && atomic_load(&receipts)==0 && atomic_load(&epochs)==0);
        HdfDestoryVNodeAdapterClient(client);
    }
}
static void read_cancellation(bool error)
{
    struct HdfVNodeAdapterClient *client=client_new(); struct read_job job; pthread_t reader;
    struct HdfEventDelivery *old=tracked(client,51),*fresh;
    read_init(&job,client,32); arm_hook(HOOK_PAYLOAD); if(error) atomic_store(&fail_to,HOOK_PAYLOAD);
    spawn(&reader,read_thread,&job); await_hook();
    HdfVNodeAdapterClientStopListening(client); HdfVNodeAdapterClientStartListening(client);
    status_is(old,HDF_EVENT_DELIVERY_CANCELLED,HDF_EVENT_CANCEL_STOP);
    fresh=tracked(client,52); /* Does not wait for a reader's user copy. */
    release_hook(); join(reader); assert(job.result==(error?HDF_ERR_IO:0));
    status_is(old,HDF_EVENT_DELIVERY_CANCELLED,HDF_EVENT_CANCEL_STOP);
    status_is(fresh,HDF_EVENT_DELIVERY_QUEUED,HDF_EVENT_CANCEL_NONE);
    assert(read_event(client)==52); HdfEventDeliveryPut(fresh); HdfDestoryVNodeAdapterClient(client);
    status_is(old,HDF_EVENT_DELIVERY_CANCELLED,HDF_EVENT_CANCEL_STOP); HdfEventDeliveryPut(old);
}
static void allocation_errors(void)
{
    for(int kind=KIND_FRAME;kind<=KIND_RECEIPT;++kind) {
        if(kind==KIND_CLIENT) continue;
        struct HdfVNodeAdapterClient *client=client_new(); struct HdfEventDelivery sentinel={0}, *delivery=&sentinel;
        atomic_store(&fail_kind,kind);
        assert(HdfDeviceSendEventToClientTracked(&client->ioServiceClient,61,&data,&delivery)==HDF_DEV_ERR_NO_MEMORY);
        assert(delivery==NULL && client->eventCount==0 && client->eventQueueSize==0);
        assert(atomic_load(&frames)==0 && atomic_load(&buffers)==0 && atomic_load(&epochs)==0 && atomic_load(&receipts)==0);
        HdfDestoryVNodeAdapterClient(client);
    }
    struct HdfVNodeAdapterClient *client=client_new(); struct HdfEventDelivery sentinel={0};
    struct HdfEventDelivery *old=tracked(client,62),*failed=&sentinel;
    atomic_store(&fail_kind,KIND_RECEIPT);
    assert(HdfDeviceSendEventToClientTracked(&client->ioServiceClient,63,&data,&failed)==HDF_DEV_ERR_NO_MEMORY && failed==NULL);
    assert(client->eventCount==1 && atomic_load(&epochs)==1 && atomic_load(&receipts)==1);
    status_is(old,HDF_EVENT_DELIVERY_QUEUED,HDF_EVENT_CANCEL_NONE);
    atomic_store(&fail_clone,1);
    assert(HdfDeviceSendEventToClientTracked(&client->ioServiceClient,64,&data,&failed)==HDF_DEV_ERR_NO_MEMORY && failed==NULL);
    assert(client->eventCount==1); HdfDestoryVNodeAdapterClient(client); HdfEventDeliveryPut(old);
}
static void early_put(void)
{
    struct HdfVNodeAdapterClient *client=client_new(); struct HdfEventDelivery *delivery=tracked(client,65);
    HdfEventDeliveryPut(delivery); assert(atomic_load(&receipts)==1);
    assert(read_event(client)==65); assert(atomic_load(&receipts)==0 && atomic_load(&epochs)==1);
    HdfDestoryVNodeAdapterClient(client);
}
static void contracts(void)
{
    struct HdfVNodeAdapterClient *client=client_new(); struct HdfEventDelivery sentinel={0}, *delivery=&sentinel;
    struct HdfEventDeliveryStatus status={HDF_EVENT_DELIVERY_CONSUMED,HDF_EVENT_CANCEL_NONE};
    assert(HdfEventDeliveryQuery(NULL,&status)==HDF_ERR_INVALID_PARAM && status.state==HDF_EVENT_DELIVERY_CONSUMED);
    assert(HdfEventDeliveryQuery(&sentinel,NULL)==HDF_ERR_INVALID_PARAM); HdfEventDeliveryPut(NULL);
    assert(HdfDeviceSendEventToClientTracked(&client->ioServiceClient,1,&data,NULL)==HDF_ERR_INVALID_PARAM);
    assert(HdfDeviceSendEventToClientTracked(NULL,1,&data,&delivery)==HDF_ERR_INVALID_PARAM && delivery==NULL);
    assert(HdfDeviceSendEventToClientTracked(&client->ioServiceClient,1,NULL,&delivery)==HDF_ERR_INVALID_PARAM && delivery==NULL);
    HdfVNodeAdapterClientStopListening(client); delivery=&sentinel;
    assert(HdfDeviceSendEventToClientTracked(&client->ioServiceClient,1,&data,&delivery)==HDF_DEV_ERR_NODATA && delivery==NULL);
    assert(HdfDeviceSendEventToClient(&client->ioServiceClient,1,&data)==0);
    assert(client->eventCount==0 && atomic_load(&receipts)==0 && atomic_load(&epochs)==0);
    HdfVNodeAdapterClientStartListening(client);
    assert(HdfVNodeAdapterSendDevEvent(&adapter,NULL,91,&data)==0);
    struct file file={.private_data=client};
    assert(HdfVNodeAdapterPoll(&file,NULL)==POLLIN && read_event(client)==91);
    HdfVNodeAdapterClientWakeup(client); assert(HdfVNodeAdapterPoll(&file,NULL)==POLLIN);
    assert(HdfVNodeAdapterPoll(&file,NULL)==0);
    HdfDestoryVNodeAdapterClient(client);
}
struct query_job {struct HdfEventDelivery *delivery; atomic_int stop,ready;};
static void *query_thread(void *opaque)
{
    struct query_job *job=opaque; struct HdfEventDeliveryStatus status;
    atomic_store(&job->ready,1);
    while(!atomic_load(&job->stop)) {
        assert(HdfEventDeliveryQuery(job->delivery,&status)==0);
        assert((status.state==HDF_EVENT_DELIVERY_QUEUED && status.reason==HDF_EVENT_CANCEL_NONE) ||
               (status.state==HDF_EVENT_DELIVERY_CANCELLED && status.reason==HDF_EVENT_CANCEL_CLOSE));
    }
    return NULL;
}
static void query_after_close(void)
{
    struct HdfVNodeAdapterClient *client=client_new(); struct query_job job={.delivery=tracked(client,81)};
    pthread_t query; spawn(&query,query_thread,&job);
    while(!atomic_load(&job.ready)) {}
    HdfDestoryVNodeAdapterClient(client); status_is(job.delivery,HDF_EVENT_DELIVERY_CANCELLED,HDF_EVENT_CANCEL_CLOSE);
    atomic_store(&job.stop,1); join(query); HdfEventDeliveryPut(job.delivery);
}
int main(int argc,char **argv)
{
    assert(argc==2); begin();
    if(!strcmp(argv[1],"states")) states();
    else if(!strcmp(argv[1],"copy-errors")) copy_errors();
    else if(!strcmp(argv[1],"cancel-queued")) cancellation(false);
    else if(!strcmp(argv[1],"cancel-consumed")) cancellation(true);
    else if(!strcmp(argv[1],"overflow")) overflow();
    else if(!strcmp(argv[1],"producer-cancel")) producer_cancellation();
    else if(!strcmp(argv[1],"read-cancel-error")) read_cancellation(true);
    else if(!strcmp(argv[1],"read-cancel-success")) read_cancellation(false);
    else if(!strcmp(argv[1],"allocation-errors")) allocation_errors();
    else if(!strcmp(argv[1],"early-put")) early_put();
    else if(!strcmp(argv[1],"contracts")) contracts();
    else if(!strcmp(argv[1],"query-close")) query_after_close();
    else assert(false);
    end(); puts("PASS tracked receipt host fixtures; no kernel execution"); return 0;
}
