# SPDX-License-Identifier: Apache-2.0
"""Finite fixtures verify archive integrity, interval routing, and live retry."""
import hashlib
import http.client
import importlib.util
import io
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


MODULE = Path(__file__).resolve().parents[1] / "tools" / "donor_stream.py"
SPEC = importlib.util.spec_from_file_location("donor_stream", MODULE)
donor = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = donor
SPEC.loader.exec_module(donor)
URL = "https://fixture.invalid/update_full_base.zip"


def fixture(unsafe_name=False, wrong_component_digest=False, wrong_component_size=False):
    images = {
        "package_info": b"deviceModel=TEST-AL00\nversionCode=20700111\n",
        "system": b"system block\0" * 16384,
        "discard": bytes(range(256)) * 4096,
        "vendor": b"vendor block\xff" * 50000,
        "ramdisk": b"ramdisk content\0" * 53,
    }
    table = bytearray()
    for name, payload in images.items():
        record = bytearray(87)
        raw_name = b"/../escape" if name == "system" and unsafe_name else ("/" + name).encode()
        record[:len(raw_name)] = raw_name
        record[36] = 0
        struct.pack_into("<II", record, 47, len(payload) + int(name == "system" and wrong_component_size), 0)
        record[55:87] = hashlib.sha256(payload).digest()
        if name == "system" and wrong_component_digest:
            record[55] ^= 1
        table.extend(record)
    header = bytearray(180)
    struct.pack_into("<HH", header, 176, 5, len(table))
    update = bytes(header) + table + b"\0" * 16 + struct.pack("<HI", 8, 3) + b"sig"
    update += b"".join(images.values())
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("packageinfo.mbn", b"packageType=BASE\n")
        archive.writestr("update.bin", update)
        archive.writestr("after-update.txt", b"Must hash these archive bytes too")
    return output.getvalue(), images


class Response:
    def __init__(self, data, start, end, size, fail_after=None):
        self.data = io.BytesIO(data)
        self.status = 206
        self.headers = {"Content-Range": f"bytes {start}-{end}/{size}",
                        "Content-Length": str(end - start + 1), "ETag": '"fixture-etag"'}
        self.fail_after = fail_after
        self.delivered = 0
        self.closed = False

    def geturl(self):
        return URL

    def read(self, count=-1):
        if self.fail_after is not None and self.delivered + count >= self.fail_after:
            remaining = max(0, self.fail_after - self.delivered)
            partial = self.data.read(remaining)
            self.delivered += len(partial)
            self.fail_after = None
            raise http.client.IncompleteRead(partial, count - len(partial))
        block = self.data.read(count)
        self.delivered += len(block)
        return block

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class Transport:
    def __init__(self, package):
        self.package = package
        self.calls = []
        self.interrupt_stream_after = None

    def __call__(self, request, timeout):
        start, end = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", request.get_header("Range")).groups())
        self.calls.append((start, end))
        fail = None
        if self.interrupt_stream_after is not None and start == 0 and end == len(self.package) - 1:
            fail = self.interrupt_stream_after
            self.interrupt_stream_after = None
        return Response(self.package[start:end + 1], start, end, len(self.package), fail)


class DonorStreamTests(unittest.TestCase):
    def setUp(self):
        self.package, self.images = fixture()
        self.transport = Transport(self.package)
        self.network = patch.object(donor.urllib.request, "urlopen", self.transport)
        self.network.start()
        self.temp = tempfile.TemporaryDirectory()
        self.output = Path(self.temp.name) / "donor"

    def tearDown(self):
        self.network.stop()
        self.temp.cleanup()

    def inspect(self):
        return donor.inspect_remote(URL, len(self.package))

    def extract(self, inspection=None, digest=None, selected=("system", "vendor", "ramdisk")):
        return donor.extract(inspection or self.inspect(), self.output,
                             digest or hashlib.sha256(self.package).hexdigest(), selected)

    def test_sequential_selection_checks_package_and_component_hashes(self):
        report = self.extract()
        self.assertTrue(report["package_sha256_verified"])
        self.assertTrue(report["zip_member_crc32_verified"])
        self.assertTrue(report["zip_member_size_verified"])
        self.assertEqual(report["received_package_bytes"], len(self.package))
        for name in ("system", "vendor", "ramdisk"):
            self.assertEqual((self.output / (name + ".img")).read_bytes(), self.images[name])
        self.assertFalse((self.output / "discard.img").exists())
        self.assertEqual(set(path.name for path in self.output.iterdir()),
                         {"system.img", "vendor.img", "ramdisk.img", "extraction-report.json"})

    def test_live_transport_recovers_without_resetting_the_deflate_or_hash(self):
        inspection = self.inspect()
        data_offset = inspection["update_bin"]["data_offset"]
        interruption = data_offset + 151
        self.transport.calls.clear()
        self.transport.interrupt_stream_after = interruption
        with patch.object(donor.time, "sleep"):
            report = self.extract(inspection)
        self.assertTrue(report["package_sha256_verified"])
        self.assertIn((interruption, len(self.package) - 1), self.transport.calls)
        self.assertEqual((self.output / "vendor.img").read_bytes(), self.images["vendor"])

    def test_component_digest_failure_never_publishes_final_images(self):
        self.package, self.images = fixture(wrong_component_digest=True)
        self.transport.package = self.package
        with self.assertRaisesRegex(donor.DonorError, "Component SHA-256"):
            self.extract()
        self.assertFalse((self.output / "system.img").exists())
        report = json.loads((self.output / "extraction-report.json").read_text())
        self.assertEqual(report["status"], "incomplete")
        self.assertFalse(report["package_sha256_verified"])

    def test_whole_package_hash_covers_bytes_after_update_member(self):
        with self.assertRaisesRegex(donor.DonorError, "Complete package SHA-256"):
            self.extract(digest="f" * 64)
        report = json.loads((self.output / "extraction-report.json").read_text())
        self.assertEqual(report["received_package_bytes"], len(self.package))
        self.assertEqual(report["package_sha256_computed"], hashlib.sha256(self.package).hexdigest())
        self.assertFalse((self.output / "system.img").exists())

    def test_bad_zip_crc_is_fatal_even_when_package_hash_matches(self):
        inspection = self.inspect()
        inspection["update_bin"]["crc32"] ^= 1
        with self.assertRaisesRegex(donor.DonorError, "CRC32"):
            self.extract(inspection)
        self.assertFalse((self.output / "system.img").exists())

    def test_unsafe_component_names_are_rejected_before_extraction(self):
        self.package, self.images = fixture(unsafe_name=True)
        self.transport.package = self.package
        with self.assertRaisesRegex(donor.DonorError, "Unsafe"):
            self.inspect()
        self.assertFalse(self.output.exists())

    def test_component_table_must_close_at_the_member_extent(self):
        self.package, self.images = fixture(wrong_component_size=True)
        self.transport.package = self.package
        with self.assertRaisesRegex(donor.DonorError, "extent|close"):
            self.inspect()

    def test_header_change_after_inspection_is_rejected(self):
        inspection = self.inspect()
        inspection["component_header_sha256"] = "0" * 64
        with self.assertRaisesRegex(donor.DonorError, "changed since inspection"):
            self.extract(inspection)

    def test_existing_output_is_preserved(self):
        self.output.mkdir()
        existing = self.output / "keep.txt"
        existing.write_text("keep")
        with self.assertRaisesRegex(donor.DonorError, "absent or empty"):
            self.extract()
        self.assertEqual(existing.read_text(), "keep")

    def test_absent_component_is_not_silently_skipped(self):
        with self.assertRaisesRegex(donor.DonorError, "absent"):
            self.extract(selected=("system", "not_in_donor"))
        self.assertFalse(self.output.exists())

    def test_http_range_must_match_exact_coordinates(self):
        def wrong_range(request, timeout):
            response = self.transport(request, timeout)
            response.headers["Content-Range"] = "bytes 0-0/1"
            return response
        with patch.object(donor.urllib.request, "urlopen", wrong_range):
            with self.assertRaisesRegex(donor.DonorError, "Content-Range"):
                self.inspect()


if __name__ == "__main__":
    unittest.main()
