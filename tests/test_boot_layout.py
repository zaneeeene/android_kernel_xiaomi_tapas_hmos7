# SPDX-License-Identifier: MIT
import hashlib
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('boot_layout', Path(__file__).resolve().parents[1] / 'tools/boot_layout.py')
boot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boot)


class BootLayoutTests(unittest.TestCase):
    def image(self, kernel=b'kernel', ramdisk=b'ramdisk', signature=b'signature'):
        image = bytearray(4096)
        image[:8] = b'ANDROID!'
        struct.pack_into('<4I', image, 8, len(kernel), len(ramdisk), 0, 1584)
        struct.pack_into('<I', image, 40, 4)
        struct.pack_into('<I', image, 1580, len(signature))
        for value in (kernel, ramdisk, signature):
            image.extend(value)
            image.extend(b'\0' * (-len(image) % 4096))
        return image

    def vendor(self):
        image = bytearray(5 * 4096)
        image[:8] = b'VNDRBOOT'
        struct.pack_into('<5I', image, 8, 4, 4096, 32768, 16777216, 8)
        struct.pack_into('<IIQIIII', image, 2096, 2128, 4, 32505856, 108, 1, 108, 5)
        image[4096:4104] = b'ramdisks'
        image[8192:8196] = b'dtbs'
        struct.pack_into('<3I', image, 12288, 8, 0, 1)
        image[12300:12304] = b'boot'
        image[16384:16389] = b'a=b\n\0'
        return image

    def test_separate_kernel_and_init_boot_observations(self):
        for kernel, ramdisk in ((b'kernel', b''), (b'', b'generic ramdisk')):
            with self.subTest(kernel=kernel):
                value = self.image(kernel, ramdisk, b'')
                result = boot.inspect_bytes(value)
                self.assertEqual(result['image_sha256'], hashlib.sha256(value).hexdigest())
                self.assertEqual([x['bytes'] for x in result['components']], [len(kernel), len(ramdisk), 0])
                self.assertEqual(result['components'][1]['offset'], 8192 if kernel else 4096)
                self.assertFalse(result['target_device_verified'])
                self.assertFalse(result['physical_partition_geometry_verified'])

    def test_vendor_v4_table_offsets_and_exact_fragment_bytes(self):
        result = boot.inspect_bytes(self.vendor())
        self.assertEqual([x['offset'] for x in result['components']], [4096, 8192, 12288, 16384])
        fragment = result['vendor_ramdisk_fragments'][0]
        self.assertEqual((fragment['name'], fragment['type'], fragment['board_id']), ('boot', 1, [0] * 16))
        self.assertEqual(fragment['sha256'], hashlib.sha256(b'ramdisks').hexdigest())
        self.assertEqual(result['bootconfig_text'], 'a=b\n')

    def test_rejects_truncated_headers_and_payloads(self):
        for value in (b'ANDROID!', b'VNDRBOOT', self.image()[:4097], self.vendor()[:12290]):
            with self.subTest(length=len(value)), self.assertRaises(ValueError):
                boot.inspect_bytes(value)

    def test_rejects_unknown_format_version_and_invalid_header_size(self):
        for offset, value in ((40, 3), (20, 4096)):
            image = self.image()
            struct.pack_into('<I', image, offset, value)
            with self.assertRaises(ValueError):
                boot.inspect_bytes(image)
        with self.assertRaises(ValueError):
            boot.inspect_bytes(b'notboot!')

    def test_rejects_bad_vendor_dimensions_and_fragment_escape(self):
        for offset, value in ((12, 3000), (2112, 216), (2120, 64), (12292, 7)):
            image = self.vendor()
            struct.pack_into('<I', image, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                boot.inspect_bytes(image)

    def test_rejects_unterminated_header_strings(self):
        image = self.image()
        image[44:1580] = b'x' * 1536
        with self.assertRaises(ValueError):
            boot.inspect_bytes(image)

    def test_rejects_overlapping_vendor_fragment_extents(self):
        image = self.vendor()
        struct.pack_into('<II', image, 2112, 216, 2)
        struct.pack_into('<3I', image, 12288 + 108, 1, 7, 1)
        with self.assertRaisesRegex(ValueError, 'Overlapping'):
            boot.inspect_bytes(image)

    def test_preserves_input_and_refuses_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'boot.img'
            data = bytes(self.image())
            path.write_bytes(data)
            boot.inspect_file(path)
            self.assertEqual(path.read_bytes(), data)
            link = Path(tmp) / 'link.img'
            link.symlink_to(path)
            with self.assertRaises(ValueError):
                boot.inspect_file(link)


if __name__ == '__main__':
    unittest.main()
