# SPDX-License-Identifier: MIT
"""Execute imported dispatch/serialization C with host-only transport fixtures.

The real SBuf and secure-C implementations come from the kernel patch. Only
allocation, user copies, logs and the surrounding device types use host
fixtures. This tests reply bytes and errors, not kernel ABI or device runtime.
"""
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

from test_hdf_stack import added_files

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / 'patches/linux-6.18/0003-hdf-core-6.18.patch'
VNODE = 'drivers/hdf/framework/core/adapter/vnode/src/hdf_vnode_adapter.c'
RAW = 'drivers/hdf/framework/utils/src/hdf_sbuf_impl_raw.c'


def function(source, name):
    """Extract an actual complete function, failing if its shape is ambiguous."""
    pattern = re.compile(r'^(?:static )?[\w *]+\b' + re.escape(name)
                         + r'\([^;]*?\)\n\{', re.M)
    matches = list(pattern.finditer(source))
    if len(matches) != 1:
        raise ValueError('Expected exactly one C function: ' + name)
    start = matches[0].start()
    # Selected bodies contain no braces inside string literals or comments.
    depth = 0
    for position in range(matches[0].end() - 1, len(source)):
        if source[position] == '{':
            depth += 1
        elif source[position] == '}':
            depth -= 1
            if depth == 0:
                return source[start:position + 1] + '\n'
    raise ValueError('Unclosed C function: ' + name)


HARNESS = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hdf_sbuf.h"
#include "osal_mem.h"
#include "hdf_core_log.h"

/* Host fixtures: no kernel or product implementation is replaced. */
void *OsalMemAlloc(size_t n) { return malloc(n); }
void *OsalMemCalloc(size_t n) { return calloc(1, n); }
void OsalMemFree(void *p) { free(p); }
static int CopyFromUser(void *dst, const void *src, size_t n)
{ memcpy(dst, src, n); return 0; }
static int CopyToUser(void *dst, const void *src, size_t n)
{ memcpy(dst, src, n); return 0; }
#define CONTAINER_OF(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define VOID_DATA_SIZE 4
#define MAX_RW_SIZE (1024 * 1204)
#define SERVICE_POLICY_CAPACITY 2

struct HdfObject { int id; };
struct HdfDeviceObject;
struct HdfDeviceIoClient { struct HdfDeviceObject *device; void *priv; };
struct IDeviceIoService {
    int (*Dispatch)(struct HdfDeviceIoClient *, int, struct HdfSBuf *, struct HdfSBuf *);
};
struct HdfDeviceObject { struct IDeviceIoService *service; };
struct HdfIoDispatcher {
    int (*Dispatch)(struct HdfObject *, int, struct HdfSBuf *, struct HdfSBuf *);
};
struct HdfIoService {
    struct HdfObject object;
    struct HdfObject *target;
    struct HdfIoDispatcher *dispatcher;
};
struct HdfIoServiceKClient {
    struct HdfIoService ioService;
    struct HdfDeviceIoClient client;
};
struct HdfVNodeAdapter { struct HdfIoService ioService; };
struct HdfVNodeAdapterClient {
    struct HdfVNodeAdapter *adapter;
    struct HdfDeviceIoClient ioServiceClient;
    struct HdfIoService *serv;
};
struct HdfDeviceNode { struct HdfDeviceObject deviceObject; int policy; };
/* IMPORTED_WRITE_READ_LAYOUT */

/* IMPORTED_FUNCTIONS */

static struct HdfDeviceIoClient *seenClient;
static int calls;
static int FixtureDispatch(struct HdfDeviceIoClient *client, int cmd,
    struct HdfSBuf *data, struct HdfSBuf *reply)
{
    (void)data;
    seenClient = client;
    calls++;
    if (cmd == 2) {
        assert(HdfSbufWriteUint64(reply, UINT64_C(0x0123456789abcdef)));
    } else if (cmd == 3) {
        assert(HdfSbufWriteUint8(reply, 0x5a));
    } else if (cmd == 4) {
        return HDF_ERR_IO;
    }
    return HDF_SUCCESS;
}

static void AssertEmpty(struct HdfSBuf *reply)
{
    unsigned char out[16];
    memset(out, 0xa5, sizeof(out));
    assert(HdfSbufGetDataSize(reply) == 0);
    assert(HdfSbufCopyToUser(reply, out, sizeof(out)) == HDF_SUCCESS);
    for (size_t i = 0; i < sizeof(out); i++) assert(out[i] == 0xa5);
}

static void DirectValidation(void)
{
    struct HdfSBuf *reply = HdfSbufObtainDefaultSize();
    struct HdfIoDispatcher dispatcher = { .Dispatch = HdfKIoServiceDispatch };
    struct HdfIoServiceKClient client = { .ioService.dispatcher = &dispatcher };
    struct IDeviceIoService service = { .Dispatch = FixtureDispatch };
    struct HdfDeviceObject device = { .service = &service };
    assert(reply != NULL);
    assert(HdfSbufWriteUint64(reply, UINT64_C(0xfedcba9876543210)));
    assert(HdfKIoServiceDispatch(NULL, 1, NULL, reply) == HDF_ERR_INVALID_PARAM);
    AssertEmpty(reply);
    assert(HdfSbufWriteUint64(reply, UINT64_C(0xfedcba9876543210)));
    client.ioService.dispatcher = NULL;
    assert(HdfKIoServiceDispatch(&client.ioService.object, 1, NULL, reply) == HDF_ERR_INVALID_PARAM);
    AssertEmpty(reply);
    client.ioService.dispatcher = &dispatcher;
    assert(HdfSbufWriteUint64(reply, UINT64_C(0xfedcba9876543210)));
    assert(HdfKIoServiceDispatch(&client.ioService.object, 1, NULL, reply) == HDF_ERR_INVALID_OBJECT);
    AssertEmpty(reply);
    client.client.device = &device;
    service.Dispatch = NULL;
    assert(HdfSbufWriteUint64(reply, UINT64_C(0xfedcba9876543210)));
    assert(HdfKIoServiceDispatch(&client.ioService.object, 1, NULL, reply) == HDF_ERR_INVALID_OBJECT);
    AssertEmpty(reply);
    assert(calls == 0);
    HdfSbufRecycle(reply);
}

static void VnodeReply(int command)
{
    unsigned char output[16];
    struct IDeviceIoService methods = { .Dispatch = FixtureDispatch };
    struct HdfDeviceObject device = { .service = &methods };
    struct HdfIoDispatcher dispatcher = { .Dispatch = HdfKIoServiceDispatch };
    struct HdfIoServiceKClient target = {
        .ioService.dispatcher = &dispatcher, .client.device = &device,
    };
    struct HdfVNodeAdapter adapter = { .ioService = {
        .target = &target.ioService.object, .dispatcher = &dispatcher,
    }};
    struct HdfVNodeAdapterClient caller = { .adapter = &adapter, .serv = &adapter.ioService };
    struct HdfWriteReadBuf bwr = {
        .cmdCode = command, .readSize = sizeof(output),
        .readBuffer = (uintptr_t)output, .readConsumed = UINT32_MAX,
    };
    memset(output, 0xa5, sizeof(output));
    assert(HdfVNodeAdapterServCall(&caller, (uintptr_t)&bwr) ==
        (command == 4 ? HDF_ERR_IO : HDF_SUCCESS));
    assert(calls == 1 && seenClient == &target.client);
    if (command == 1 || command == 4) {
        assert(bwr.readConsumed == 0);
        for (size_t i = 0; i < sizeof(output); i++) assert(output[i] == 0xa5);
    } else if (command == 2) {
        uint64_t value;
        assert(bwr.readConsumed == sizeof(value));
        memcpy(&value, output, sizeof(value));
        assert(value == UINT64_C(0x0123456789abcdef));
        for (size_t i = sizeof(value); i < sizeof(output); i++) assert(output[i] == 0xa5);
    } else {
        assert(bwr.readConsumed == 4);
        assert(output[0] == 0x5a);
        for (size_t i = 1; i < 4; i++) assert(output[i] == 0);
        for (size_t i = 4; i < sizeof(output); i++) assert(output[i] == 0xa5);
    }
}

static void PreserveContextConsumer(void)
{
    struct HdfSBuf *reply = HdfSbufObtainDefaultSize();
    struct IDeviceIoService methods = { .Dispatch = FixtureDispatch };
    struct HdfDeviceNode node = {
        .deviceObject.service = &methods, .policy = SERVICE_POLICY_CAPACITY,
    };
    struct HdfDeviceIoClient client = { .device = &node.deviceObject };
    assert(reply != NULL);
    assert(HdfSbufWriteUint64(reply, (uintptr_t)&client));
    assert(DeviceNodeExtDispatch((struct HdfObject *)&node.deviceObject, 3, NULL, reply) == HDF_SUCCESS);
    assert(calls == 1 && seenClient == &client);
    assert(HdfSbufGetDataSize(reply) == 4);
    assert(HdfSbufGetData(reply)[0] == 0x5a);
    for (size_t i = 1; i < 4; i++) assert(HdfSbufGetData(reply)[i] == 0);
    HdfSbufRecycle(reply);
}

static void BoundAndMove(void)
{
    uint64_t external[2] = { UINT64_MAX, UINT64_MAX };
    struct HdfSBuf *bound = HdfSbufBind((uintptr_t)external, sizeof(external));
    struct HdfSBuf *owned = HdfSbufObtainDefaultSize();
    struct HdfSBuf *moved;
    uint64_t value = 0;
    assert(bound != NULL && owned != NULL);
    HdfSbufFlush(bound);
    assert(HdfSbufGetDataSize(bound) == 0);
    /* Flush keeps its reset/reuse semantics for caller-owned memory. */
    assert(external[0] == UINT64_MAX && external[1] == UINT64_MAX);
    assert(HdfSbufWriteUint8(bound, 0x5a));
    assert(HdfSbufGetDataSize(bound) == 4);
    assert(((unsigned char *)external)[0] == 0x5a);
    for (size_t i = 1; i < 4; i++) assert(((unsigned char *)external)[i] == 0);
    for (size_t i = 4; i < sizeof(external); i++) assert(((unsigned char *)external)[i] == 0xff);
    HdfSbufRecycle(bound);
    assert(HdfSbufWriteUint64(owned, UINT64_C(0xabcdef0123456789)));
    moved = HdfSbufMove(owned);
    assert(moved != NULL && HdfSbufGetDataSize(owned) == 0);
    assert(HdfSbufReadUint64(moved, &value) && value == UINT64_C(0xabcdef0123456789));
    HdfSbufRecycle(owned);
    HdfSbufRecycle(moved);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    if (!strcmp(argv[1], "validation")) DirectValidation();
    else if (!strcmp(argv[1], "context")) PreserveContextConsumer();
    else if (!strcmp(argv[1], "bound-move")) BoundAndMove();
    else VnodeReply(atoi(argv[1]));
    return 0;
}
'''


class HdfReplySecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = added_files(PATCH.read_text())
        compiler = shlex.split(os.environ.get('CC', 'cc'))
        if not compiler or shutil.which(compiler[0]) is None:
            raise unittest.SkipTest('Host C compiler unavailable; kernel/VM validation still required')
        cls.temporary = tempfile.TemporaryDirectory(prefix='hdf-reply-')
        cls.addClassCleanup(cls.temporary.cleanup)
        tree = Path(cls.temporary.name)
        for relative, data in cls.files.items():
            path = tree / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        shim = tree / 'host-only'
        shim.mkdir()
        (shim / 'hdf_types.h').write_text(
            '#include <stdint.h>\n#include <stdbool.h>\n#include <stddef.h>\n#include <string.h>\n')
        (shim / 'hdf_log_adapter.h').write_text(''.join(
            '#define HDF_LOG' + level + '_WRAPPER(...) ((void)0)\n' for level in 'VDIWE'))
        vnode = cls.files[VNODE].decode()
        selected = ''.join(function(vnode, name) for name in (
            'HdfKIoServiceDispatch', 'HdfSbufCopyFromUser', 'HdfSbufCopyToUser',
            'HdfVNodeAdapterServCall'))
        selected += function(cls.files[
            'drivers/hdf/framework/core/common/src/hdf_device_node_ext.c'].decode(), 'DeviceNodeExtDispatch')
        header = cls.files['drivers/hdf/inner_api/core/hdf_io_service.h'].decode()
        layouts = re.findall(r'^struct HdfWriteReadBuf \{\n.*?^\};', header, re.M | re.S)
        if len(layouts) != 1:
            raise ValueError('Expected the actual imported dispatch wire layout')
        harness = tree / 'reply-security.c'
        harness.write_text(HARNESS.replace('/* IMPORTED_FUNCTIONS */', selected)
                          .replace('/* IMPORTED_WRITE_READ_LAYOUT */', layouts[0]))
        hdf = tree / 'drivers/hdf'
        include_dirs = [shim, hdf / 'inner_api/utils', hdf / 'inner_api/osal/shared',
                        hdf / 'framework/utils/include', hdf / 'securec/include', hdf / 'securec/src']
        sources = [hdf / 'framework/utils/src/hdf_sbuf.c',
                   hdf / 'framework/utils/src/hdf_sbuf_impl_raw.c',
                   hdf / 'securec/src/memcpy_s.c', hdf / 'securec/src/memset_s.c', harness]
        cls.executable = tree / 'reply-security'
        result = subprocess.run(compiler + ['-std=gnu11', '-D__LITEOS__', '-Wall', '-Wextra', '-Werror']
                                + ['-I' + str(path) for path in include_dirs]
                                + [str(path) for path in sources] + ['-o', str(cls.executable)],
                                text=True, capture_output=True, timeout=60)
        if result.returncode:
            raise AssertionError('Real HDF/SBuf host harness failed to compile:\n' + result.stderr)

    def run_case(self, mode):
        result = subprocess.run([str(self.executable), mode], text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, mode + ': ' + result.stderr)

    def test_empty_reply_never_copies_internal_client_pointer(self):
        self.run_case('1')

    def test_full_driver_reply_retains_exact_payload_and_length(self):
        self.run_case('2')

    def test_one_byte_reply_cannot_copy_pointer_bytes_as_alignment_padding(self):
        self.run_case('3')

    def test_driver_error_retains_error_without_private_reply(self):
        self.run_case('4')

    def test_validation_errors_do_not_leave_private_reply(self):
        self.run_case('validation')

    def test_device_node_dispatch_still_consumes_original_client_context(self):
        self.run_case('context')

    def test_bound_buffer_reset_and_move_semantics_are_preserved(self):
        self.run_case('bound-move')

    def test_service_manager_still_consumes_then_flushes_private_context(self):
        source = self.files['drivers/hdf/framework/core/manager/src/devsvc_manager_ext.c'].decode()
        dispatch = function(source, 'DeviceSvcMgrDispatch')
        self.assertLess(dispatch.index('HdfSbufReadUint64(reply, &ioClientPtr)'),
                        dispatch.index('HdfSbufFlush(reply)'))
        self.assertLess(dispatch.index('HdfSbufFlush(reply)'), dispatch.index('switch (cmdId)'))


if __name__ == '__main__':
    unittest.main()
