#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Inspect Android v4 boot containers without modifying or executing their data."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

MAX_IMAGE_BYTES = 512 << 20
BOOT_V4_HEADER_BYTES = 1584
VENDOR_V4_HEADER_BYTES = 2128
VENDOR_V4_ENTRY_BYTES = 108
FORMAT_REFERENCE = {
    'repository': 'https://android.googlesource.com/platform/system/tools/mkbootimg',
    'commit': 'd2bb0af5ba6d3198a3e99529c97eda1be0b5a093',
    'path': 'include/bootimg/bootimg.h',
    'sha256': '9adba595989e15b3343969cdc508df666e0c05d3b8a38aa362bd9945302c814e',
}


def align(value, page):
    return (value + page - 1) // page * page


def cstring(value):
    if b'\0' not in value:
        raise ValueError('Unterminated fixed-size header string')
    return value.split(b'\0', 1)[0].decode('utf-8', 'strict')


def inspect_bytes(data):
    """Return observed layout only; file length is not physical partition size."""
    if not 8 <= len(data) <= MAX_IMAGE_BYTES:
        raise ValueError('Image size outside supported inspection budget')
    components = []

    def component(name, offset, size):
        if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
            raise ValueError('Truncated or out-of-range component: ' + name)
        row = {'name': name, 'offset': offset, 'bytes': size,
               'sha256': hashlib.sha256(memoryview(data)[offset:offset + size]).hexdigest()}
        components.append(row)
        return offset + size

    if data[:8] == b'ANDROID!':
        if len(data) < BOOT_V4_HEADER_BYTES:
            raise ValueError('Truncated boot header')
        kernel, ramdisk, os_version, header_size = struct.unpack_from('<4I', data, 8)
        version = struct.unpack_from('<I', data, 40)[0]
        if version != 4 or header_size != BOOT_V4_HEADER_BYTES:
            raise ValueError('Only the reviewed Android boot v4 header is supported')
        page = 4096
        signature = struct.unpack_from('<I', data, 1580)[0]
        end = component('kernel', page, kernel)
        end = component('ramdisk', align(end, page), ramdisk)
        end = component('boot_signature', align(end, page), signature)
        header = {'kind': 'boot', 'version': version, 'bytes': header_size,
                  'page_size': page, 'os_version_encoded': os_version,
                  'cmdline': cstring(data[44:1580]),
                  'reserved_hex': data[24:40].hex()}
        details = {}
    elif data[:8] == b'VNDRBOOT':
        if len(data) < VENDOR_V4_HEADER_BYTES:
            raise ValueError('Truncated vendor boot header')
        version, page, kernel_addr, ramdisk_addr, ramdisk = struct.unpack_from('<5I', data, 8)
        size, dtb, dtb_addr, table, count, entry_size, bootconfig = struct.unpack_from('<IIQIIII', data, 2096)
        if version != 4 or size != VENDOR_V4_HEADER_BYTES:
            raise ValueError('Only the reviewed vendor boot v4 header is supported')
        if page < size or page > 65536 or page & (page - 1):
            raise ValueError('Invalid vendor boot page size')
        if entry_size < VENDOR_V4_ENTRY_BYTES or count > 4096 or table != count * entry_size:
            raise ValueError('Invalid vendor ramdisk table dimensions')
        ramdisk_offset = align(size, page)
        end = component('vendor_ramdisk', ramdisk_offset, ramdisk)
        end = component('dtb', align(end, page), dtb)
        table_offset = align(end, page)
        end = component('vendor_ramdisk_table', table_offset, table)
        end = component('bootconfig', align(end, page), bootconfig)
        fragments = []
        occupied = []
        for index in range(count):
            entry = table_offset + index * entry_size
            fragment_size, offset, kind = struct.unpack_from('<3I', data, entry)
            if offset > ramdisk or fragment_size > ramdisk - offset:
                raise ValueError('Vendor ramdisk fragment escapes payload')
            if any(fragment_size and offset < stop and start < offset + fragment_size
                   for start, stop in occupied):
                raise ValueError('Overlapping vendor ramdisk fragments')
            occupied.append((offset, offset + fragment_size))
            fragments.append({'index': index, 'offset_in_vendor_ramdisk': offset,
                              'bytes': fragment_size, 'type': kind,
                              'name': cstring(data[entry + 12:entry + 44]),
                              'board_id': list(struct.unpack_from('<16I', data, entry + 44)),
                              'sha256': hashlib.sha256(memoryview(data)[ramdisk_offset + offset:
                                                       ramdisk_offset + offset + fragment_size]).hexdigest()})
        header = {'kind': 'vendor_boot', 'version': version, 'bytes': size,
                  'page_size': page, 'kernel_address': kernel_addr,
                  'ramdisk_address': ramdisk_addr, 'dtb_address': dtb_addr,
                  'tags_address': struct.unpack_from('<I', data, 2076)[0],
                  'name': cstring(data[2080:2096]), 'cmdline': cstring(data[28:2076])}
        raw_config = data[components[-1]['offset']:end]
        details = {'vendor_ramdisk_fragments': fragments,
                   'vendor_ramdisk_unreferenced_bytes': ramdisk - sum(x['bytes'] for x in fragments),
                   'vendor_ramdisk_entry_bytes': entry_size,
                   'bootconfig_text': raw_config.rstrip(b'\0').decode('utf-8', 'strict')}
    else:
        raise ValueError('Unrecognized boot container magic')
    return {'schema': 1, 'scope': 'static-container-layout-only',
            'image_bytes': len(data), 'image_sha256': hashlib.sha256(data).hexdigest(),
            'header': header, 'components': components,
            'content_end_offset': end, 'trailing_bytes_not_interpreted': len(data) - end,
            'physical_partition_geometry_verified': False,
            'signature_authenticity_verified': False,
            'target_device_verified': False, 'firmware_executed': False,
            'format_reference': FORMAT_REFERENCE, **details}


def inspect_file(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not 8 <= path.stat().st_size <= MAX_IMAGE_BYTES:
        raise ValueError('Expected a bounded regular image file, not a symlink')
    return inspect_bytes(path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_file(args.image), indent=2))
        return 0
    except (OSError, ValueError, struct.error) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
