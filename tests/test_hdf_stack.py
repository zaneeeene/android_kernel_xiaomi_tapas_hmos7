# SPDX-License-Identifier: MIT
"""Validate the real imported HDF source package and its generated HCS.

These are source/provenance/configuration checks. They do not execute kernel
code, certify the donor ABI or stand in for an ARM64 kernel compile/runtime.
"""
import hashlib
import json
from pathlib import Path
import re
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
STACK = ROOT / 'patches/linux-6.18'


def added_files(patch):
    """Read complete added files; reject malformed or incomplete additions."""
    result = {}
    path = None
    added = False
    lines = []
    declared = None

    def finish():
        if added:
            if path in result or declared != len(lines):
                raise ValueError('Duplicate file or mismatched addition length')
            result[path] = ''.join(lines).encode()

    for line in patch.splitlines(keepends=True):
        if line.startswith('diff --git '):
            finish()
            path = line.split()[3][2:]
            if Path(path).is_absolute() or '..' in Path(path).parts:
                raise ValueError('Unsafe patch path')
            added = False
            lines = []
            declared = None
        elif line.startswith('--- /dev/null'):
            added = True
        elif added and line.startswith('@@ '):
            match = re.fullmatch(r'@@ -0,0 \+1,(\d+) @@\n', line)
            if not match or declared is not None:
                raise ValueError('Unexpected added-file hunk')
            declared = int(match.group(1))
        elif added and declared is not None:
            if not line.startswith('+'):
                raise ValueError('Non-addition in new file')
            lines.append(line[1:])
    finish()
    return result


def aligned_hcb_tree(blob):
    """Independently decode this candidate's scalar-only aligned HCB tree."""
    magic, major, minor, checksum, extent = struct.unpack_from('<IIIIi', blob)
    if (magic, major, minor, checksum) != (0xA00AA00A, 0, 7, 0):
        raise ValueError('Unexpected HCB header')
    if extent >= 0 or len(blob) != 20 - extent:
        raise ValueError('Truncated or non-aligned HCB')
    position = 20

    def number(width=4):
        nonlocal position
        if position + width > len(blob):
            raise ValueError('Truncated integer')
        value = int.from_bytes(blob[position:position + width], 'little')
        position += width
        return value

    def string():
        nonlocal position
        end = blob.index(0, position)
        value = blob[position:end].decode('ascii')
        position = (end + 4) & ~3
        return value

    def node():
        nonlocal position
        if number() != 1:
            raise ValueError('Expected HCB node')
        name = string()
        length = number()
        end = position + length
        if end > len(blob):
            raise ValueError('Truncated node')
        attrs, children = {}, {}
        while position < end:
            prefix = int.from_bytes(blob[position:position + 4], 'little')
            if prefix == 1:
                child_name, child = node()
                if child_name in children:
                    raise ValueError('Duplicate child')
                children[child_name] = child
            elif prefix == 2:
                number()
                key = string()
                kind = number()
                if kind == 0x14:
                    value = string()
                elif kind in (0x10, 0x11, 0x12, 0x13):
                    value = number(8 if kind == 0x13 else 4)
                else:
                    raise ValueError('Unexpected non-scalar HCB value')
                if key in attrs:
                    raise ValueError('Duplicate attribute')
                attrs[key] = value
            else:
                raise ValueError('Unexpected node opcode')
        if position != end:
            raise ValueError('Node extent mismatch')
        return name, {'attrs': attrs, 'children': children}

    name, tree = node()
    if name != 'root' or position != len(blob):
        raise ValueError('Unconsumed HCB data')
    return tree


class HdfSourcePackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads((STACK / 'hdf-core-source-sha256.json').read_text())
        cls.patch = (STACK / cls.record['patch']).read_bytes()
        cls.files = added_files(cls.patch.decode())

    def test_patch_and_every_installed_file_match_provenance(self):
        self.assertEqual(hashlib.sha256(self.patch).hexdigest(), self.record['sha256'])
        records = self.record['files']
        self.assertEqual(len(records), len({entry['path'] for entry in records}))
        self.assertEqual(set(self.files), {entry['path'] for entry in records})
        for entry in records:
            data = self.files[entry['path']]
            self.assertEqual(len(data), entry['bytes'], entry['path'])
            self.assertEqual(hashlib.sha256(data).hexdigest(), entry['sha256'], entry['path'])
            if 'source_sha256' in entry:
                self.assertRegex(entry['source_sha256'], r'^[0-9a-f]{64}$')
                self.assertRegex(entry['source_git_blob_sha1'], r'^[0-9a-f]{40}$')
        self.assertFalse(self.record['harmonyos7_abi_verified'])
        self.assertFalse(self.record['harmonyos7_boot_verified'])
        self.assertFalse(self.record['harmonyos7_driver_runtime_verified'])

    def test_pins_license_texts_and_functional_edit_boundary(self):
        lock = json.loads((ROOT / 'sources.lock.json').read_text())
        pinned = next(item for item in lock['references'] if item['repo'] == 'openharmony/drivers_hdf_core')
        upstreams = {item['name']: item for item in self.record['upstreams']}
        self.assertEqual(upstreams['drivers_hdf_core']['commit'], pinned['commit'])
        self.assertEqual(upstreams['bounds_checking_function']['commit'],
                         '61baa7a3eb9347efca58397d1d0504faa96d79f0')
        self.assertIn(b'GNU GENERAL PUBLIC LICENSE', self.files['drivers/hdf/LICENSES/GPL-2.0'])
        self.assertIn(b'Redistribution and use in source and binary forms', self.files['drivers/hdf/LICENSE'])
        self.assertIn(b'Mulan Permissive Software License', self.files['drivers/hdf/securec/LICENSE'])
        functional = {entry['path'] for entry in self.record['files']
                      if entry.get('modified') and not entry.get('normalization_only')}
        self.assertEqual(functional, {
            'drivers/hdf/framework/core/adapter/vnode/src/hdf_vnode_adapter.c',
            'drivers/hdf/framework/core/common/src/buildin_config_entry.c',
            'drivers/hdf/framework/core/common/src/devmgr_service_start.c',
            'drivers/hdf/framework/core/common/src/hdf_device_node_ext.c',
            'drivers/hdf/framework/core/host/include/devsvc_manager_clnt.h',
            'drivers/hdf/framework/core/host/src/hdf_device_node.c',
            'drivers/hdf/framework/core/host/src/hdf_driver_loader.c',
            'drivers/hdf/framework/core/host/src/hdf_power_manager.c',
            'drivers/hdf/framework/core/manager/src/devmgr_service.c',
            'drivers/hdf/framework/core/manager/src/devsvc_manager.c',
            'drivers/hdf/framework/core/manager/src/devsvc_manager_ext.c',
            'drivers/hdf/framework/core/manager/src/servstat_listener_holder.c',
            'drivers/hdf/framework/core/shared/src/service_status.c',
            'drivers/hdf/framework/utils/include/hdf_sbuf_impl.h',
            'drivers/hdf/framework/utils/src/hdf_sbuf.c',
            'drivers/hdf/framework/utils/src/hdf_sbuf_impl_raw.c',
            'drivers/hdf/inner_api/host/shared/hdf_device_object.h',
            'drivers/hdf/inner_api/utils/hdf_sbuf.h',
            'drivers/hdf/khdf/manager/src/devmgr_pm_reg.c',
            'drivers/hdf/khdf/manager/src/hdf_kevent.c',
            'drivers/hdf/khdf/osal/src/osal_cdev.c',
            'drivers/hdf/khdf/osal/src/osal_deal_log_format.c',
            'drivers/hdf/khdf/osal/src/osal_thread.c',
            'drivers/hdf/securec/include/securec.h',
            'drivers/hdf/securec/src/input.inl',
        })
        host_patch = self.record['hcs']['host_patch']
        self.assertEqual(hashlib.sha256((STACK / host_patch['path']).read_bytes()).hexdigest(),
                         host_patch['sha256'])

    def test_kbuild_compiles_every_selected_unit_and_keeps_real_registration(self):
        makefile = self.files['drivers/hdf/Makefile'].decode()
        objects = re.findall(r'^\t(\S+)\.o(?: \\)?$', makefile, re.M)
        compiled = {'drivers/hdf/' + name + '.c' for name in objects}
        self.assertEqual(len(objects), len(compiled))
        self.assertEqual(compiled, {path for path in self.files if path.endswith('.c')})
        driver = self.files['drivers/hdf/khdf/manager/src/hdf_kevent.c']
        self.assertIn(b'HDF_INIT(g_hdfKeventDriverEntry)', driver)
        self.assertIn(b'.moduleName = "HDF_KEVENT"', driver)
        self.assertIn(b'register_pm_notifier', driver)
        self.assertIn(b'HdfDeviceSendEventToClient', driver)
        self.assertIn(b'KEEP(*(.hdf.driver))', self.patch)
        self.assertIn(b'_hdf_drivers_start = .;', self.patch)
        self.assertIn(b'_hdf_drivers_end = .;', self.patch)

    def test_generated_hcb_registers_only_the_real_kernel_event_driver(self):
        generated = self.files['drivers/hdf/config/hdf_config_hex.c'].decode()
        array = re.search(r'g_hdfConfigEntrySymbol\[\] = \{(.*?)\};', generated, re.S).group(1)
        blob = bytes(int(value, 16) for value in re.findall(r'0x([0-9a-fA-F]{2})', array))
        self.assertEqual(len(blob), self.record['hcs']['hcb_bytes'])
        self.assertEqual(hashlib.sha256(blob).hexdigest(), self.record['hcs']['hcb_sha256'])
        tree = aligned_hcb_tree(blob)
        self.assertEqual(tree['attrs']['module'], 'tapas_hdf_core')
        device_info = tree['children']['device_info']
        self.assertEqual(device_info['attrs']['match_attr'], 'hdf_manager')
        self.assertEqual(set(device_info['children']), {'kevent_host'})
        host = device_info['children']['kevent_host']
        self.assertEqual(host['attrs']['hostName'], 'hdf_kevent_host')
        self.assertEqual(set(host['children']), {'kevent_device'})
        device = host['children']['kevent_device']
        self.assertEqual(set(device['children']), {'kevent_node'})
        service = device['children']['kevent_node']['attrs']
        self.assertEqual(service, {
            'policy': 2, 'priority': 0, 'preload': 0, 'permission': 0o660,
            'moduleName': 'HDF_KEVENT', 'serviceName': 'hdf_kevent',
            'deviceMatchAttr': 'hdf_kevent',
        })
        with self.assertRaises(ValueError):
            aligned_hcb_tree(blob[:-4])


if __name__ == '__main__':
    unittest.main()
