#!/usr/bin/env python3
"""Inspect and stream a public Huawei FULL BASE ZIP without storing its archive.

SPDX-License-Identifier: Apache-2.0

Independent parser for the documented OpenHarmony L2 package format. Format
reference: openharmony/update_packaging_tools, commit
bc216e95ea11ecd1c057ab66db9f0dd1d39f0865/create_update_package.py.
No firmware program, archive helper, or downloaded source is executed.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import asdict, dataclass


MATE60_URL = (
    "https://update.dbankcdn.com/download/data/pub_13/HWHOTA_hota_900_9/"
    "e6/v3/08oAwLtsRE2HVy4eYFB0AA/full/update_full_base.zip"
)
MATE60_SIZE = 6_951_202_460
MATE60_SHA256 = "cc9602470e03cfae71302ff2c785c62fa63a0cc6e69ab5d323003f85288bfc69"
DEFAULT_COMPONENTS = ("system", "sys_prod", "chip_prod", "vendor", "ramdisk", "patch", "cust")
CHUNK = 1 << 20
MAX_HEADER = 1 << 20
MAX_CD = 1 << 20
MAX_MEMBER = 16 << 30
NAME = re.compile(r"/[A-Za-z0-9_]{1,31}\Z")


class DonorError(Exception):
    """An observed format, integrity, resource, or transport failure."""


def _url(url: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise DonorError("Use a public HTTPS URL without embedded credentials")
    if parsed.fragment:
        raise DonorError("Archive URLs must not contain a fragment")


def _response_headers(response, url: str, start: int, end: int, size: int) -> str | None:
    if urllib.parse.urlsplit(response.geturl()).scheme != "https":
        raise DonorError("HTTPS redirect downgraded the archive transport")
    expected = f"bytes {start}-{end}/{size}"
    if response.status != 206 or response.headers.get("Content-Range") != expected:
        raise DonorError(f"Expected HTTP 206 Content-Range {expected!r}")
    encoding = response.headers.get("Content-Encoding", "identity")
    if encoding not in ("identity", ""):
        raise DonorError("Unexpected HTTP content encoding")
    length = response.headers.get("Content-Length")
    if length is not None and int(length) != end - start + 1:
        raise DonorError("HTTP range Content-Length mismatch")
    return response.headers.get("ETag")


def read_range(url: str, start: int, end: int, size: int, etag: str | None = None) -> tuple[bytes, str | None]:
    """Read one bounded metadata range, requiring the requested coordinates."""
    _url(url)
    if start < 0 or end < start or end >= size or end - start + 1 > CHUNK:
        raise DonorError("Metadata range exceeds its bound")
    headers = {"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity", "User-Agent": "tapas-hmos7-donor/1"}
    if etag:
        headers["If-Match"] = etag
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=45) as response:
        observed_etag = _response_headers(response, url, start, end, size)
        if etag and observed_etag != etag:
            raise DonorError("Archive ETag changed during metadata inspection")
        data = response.read(end - start + 2)
    if len(data) != end - start + 1:
        raise DonorError("Short or overlong metadata range")
    return data, observed_etag


@dataclass(frozen=True)
class ZipMember:
    name: str
    method: int
    crc32: int
    compressed_size: int
    size: int
    header_offset: int
    flags: int
    data_offset: int = 0


@dataclass(frozen=True)
class Component:
    name: str
    size: int
    original_size: int
    kind: int
    sha256: str
    offset: int


def parse_components(prefix: bytes | bytearray, member_size: int) -> tuple[list[Component], int] | None:
    """Parse the selected type-8 L2 format, or request more bounded prefix data.

    Each 87-byte record contains two distinct u32 size fields at +47/+51.
    The +55..+86 bytes are an image digest, not GUIDs. This package is not
    identified by its stale generic packaging-header software-version text.
    """
    if len(prefix) < 180:
        return None
    table_type, length = struct.unpack_from("<HH", prefix, 176)
    if table_type != 5 or length == 0 or length % 87:
        raise DonorError("Unsupported L2 component table")
    sigoff = 180 + length + 16
    if sigoff + 6 > MAX_HEADER:
        raise DonorError("Component/signature header exceeds its bound")
    if len(prefix) < sigoff + 6:
        return None
    signature_type, signature_size = struct.unpack_from("<HI", prefix, sigoff)
    if signature_type != 8:
        raise DonorError("Only the inspected type-8 signature layout is supported")
    data_offset = sigoff + 6 + signature_size
    if data_offset > MAX_HEADER or data_offset < sigoff + 6:
        raise DonorError("Signature block exceeds its bound")
    if len(prefix) < data_offset:
        return None
    components = []
    seen = set()
    cursor = data_offset
    for position in range(180, 180 + length, 87):
        record = prefix[position:position + 87]
        try:
            name = bytes(record[:32]).split(b"\0", 1)[0].decode("ascii")
        except UnicodeDecodeError as exc:
            raise DonorError("Non-ASCII component name") from exc
        if not NAME.fullmatch(name) or name[1:] in seen:
            raise DonorError("Unsafe or duplicate component name")
        name = name[1:]
        seen.add(name)
        length_bytes, original_size = struct.unpack_from("<II", record, 47)
        kind = record[36]
        digest = bytes(record[55:87]).hex()
        if cursor + length_bytes > member_size:
            raise DonorError("Component exceeds update.bin extent")
        components.append(Component(name, length_bytes, original_size, kind, digest, cursor))
        cursor += length_bytes
    if cursor != member_size:
        raise DonorError("Component sizes do not close exactly at update.bin end")
    return components, data_offset


def inspect_remote(url: str, size: int) -> dict:
    """Read the ZIP directory and enough update.bin prefix for its table only."""
    if size < 22:
        raise DonorError("Archive is too small")
    tail_start = max(0, size - 65557)
    tail, etag = read_range(url, tail_start, size - 1, size)
    eocd = tail.rfind(b"PK\x05\x06")
    if eocd < 0 or len(tail) - eocd < 22:
        raise DonorError("No ZIP end-of-directory record")
    _, disk, cd_disk, disk_entries, entries, cd_size, cd_offset, comment_size = struct.unpack_from("<4s4H2IH", tail, eocd)
    if disk or cd_disk or disk_entries != entries or eocd + 22 + comment_size != len(tail):
        raise DonorError("Unsupported multi-disk or malformed ZIP")
    if entries == 0xffff or cd_size == 0xffffffff or cd_offset == 0xffffffff:
        locator = eocd - 20
        if locator < 0 or tail[locator:locator + 4] != b"PK\x06\x07":
            raise DonorError("Missing ZIP64 locator")
        _, zip_disk, zip64_offset, disks = struct.unpack_from("<4sIQI", tail, locator)
        if zip_disk or disks != 1:
            raise DonorError("Unsupported ZIP64 disk layout")
        header, _ = read_range(url, zip64_offset, zip64_offset + 55, size, etag)
        if header[:4] != b"PK\x06\x06" or struct.unpack_from("<II", header, 16) != (0, 0):
            raise DonorError("Malformed ZIP64 directory")
        disk_entries, entries, cd_size, cd_offset = struct.unpack_from("<4Q", header, 24)
        if disk_entries != entries:
            raise DonorError("ZIP64 entry counts differ")
    if not 0 < entries <= 4096 or not 0 < cd_size <= MAX_CD or cd_offset + cd_size > size:
        raise DonorError("ZIP directory exceeds its bound")
    directory, _ = read_range(url, cd_offset, cd_offset + cd_size - 1, size, etag)
    members = []
    position = 0
    for _ in range(entries):
        if position + 46 > len(directory):
            raise DonorError("Truncated ZIP directory")
        fields = struct.unpack_from("<4s6H3I5H2I", directory, position)
        if fields[0] != b"PK\x01\x02":
            raise DonorError("Invalid ZIP directory signature")
        flags, method, crc, compressed, expanded = fields[3], fields[4], fields[7], fields[8], fields[9]
        nl, xl, cl, member_disk, offset = fields[10], fields[11], fields[12], fields[13], fields[16]
        record_end = position + 46 + nl + xl + cl
        if record_end > len(directory) or member_disk:
            raise DonorError("Invalid ZIP directory member extent")
        try:
            name = directory[position + 46:position + 46 + nl].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DonorError("Unsupported ZIP member encoding") from exc
        extra = directory[position + 46 + nl:position + 46 + nl + xl]
        extra_pos = 0
        values = None
        while extra_pos < len(extra):
            if extra_pos + 4 > len(extra):
                raise DonorError("Truncated ZIP extra field")
            tag, extent = struct.unpack_from("<HH", extra, extra_pos)
            if extra_pos + 4 + extent > len(extra):
                raise DonorError("Truncated ZIP extra-field value")
            if tag == 1:
                values = extra[extra_pos + 4:extra_pos + 4 + extent]
            extra_pos += 4 + extent
        if expanded == 0xffffffff or compressed == 0xffffffff or offset == 0xffffffff:
            if values is None:
                raise DonorError("Missing ZIP64 member fields")
            value_pos = 0
            sizes = [expanded, compressed, offset]
            for index, value in enumerate(sizes):
                if value == 0xffffffff:
                    if value_pos + 8 > len(values):
                        raise DonorError("Truncated ZIP64 member field")
                    sizes[index] = struct.unpack_from("<Q", values, value_pos)[0]
                    value_pos += 8
            expanded, compressed, offset = sizes
        members.append(ZipMember(name, method, crc, compressed, expanded, offset, flags))
        position = record_end
    if position != len(directory):
        raise DonorError("Unparsed ZIP directory bytes")
    matches = [member for member in members if member.name == "update.bin"]
    if len(matches) != 1:
        raise DonorError("Expected exactly one top-level update.bin")
    member = matches[0]
    if member.flags & 1 or member.method != 8 or not 0 < member.size <= MAX_MEMBER:
        raise DonorError("Unsupported update.bin encryption, compression, or size")
    local, _ = read_range(url, member.header_offset, member.header_offset + 29, size, etag)
    if local[:4] != b"PK\x03\x04" or struct.unpack_from("<H", local, 8)[0] != member.method:
        raise DonorError("Local ZIP header differs from directory")
    nl, xl = struct.unpack_from("<HH", local, 26)
    data_offset = member.header_offset + 30 + nl + xl
    local_name, _ = read_range(url, member.header_offset + 30, member.header_offset + 29 + nl, size, etag)
    if local_name != b"update.bin" or data_offset + member.compressed_size > cd_offset:
        raise DonorError("Invalid update.bin payload extent")
    member = ZipMember(member.name, member.method, member.crc32, member.compressed_size, member.size,
                       member.header_offset, member.flags, data_offset)
    prefix_bytes, _ = read_range(url, data_offset, data_offset + min(member.compressed_size, 65536) - 1, size, etag)
    try:
        prefix = zlib.decompressobj(-15).decompress(prefix_bytes, MAX_HEADER)
    except zlib.error as exc:
        raise DonorError("Invalid update.bin deflate prefix") from exc
    parsed = parse_components(prefix, member.size)
    if parsed is None:
        raise DonorError("Inspected prefix did not contain the bounded component table")
    components, payload_offset = parsed
    return {
        "url": url, "archive_bytes": size, "etag": etag,
        "members": [asdict(item) for item in members],
        "update_bin": asdict(member), "components": [asdict(item) for item in components],
        "component_payload_offset": payload_offset,
        "component_header_sha256": hashlib.sha256(prefix[:payload_offset]).hexdigest(),
        "inspection_scope": "ZIP directory and bounded component header; payloads not yet verified",
    }


class RangeStream:
    """Read the whole package sequentially; recover a live stream by byte range."""

    def __init__(self, url: str, size: int, etag: str | None, retries: int = 5):
        self.url, self.size, self.etag = url, size, etag
        self.position = 0
        self.retries = retries
        self.response = None
        self.retry_events = []

    def close(self):
        if self.response is not None:
            self.response.close()
            self.response = None

    def read(self, count: int) -> bytes:
        count = min(count, CHUNK, self.size - self.position)
        if count <= 0:
            return b""
        for attempt in range(self.retries + 1):
            try:
                if self.response is None:
                    headers = {"Range": f"bytes={self.position}-{self.size - 1}",
                               "Accept-Encoding": "identity", "User-Agent": "tapas-hmos7-donor/1"}
                    if self.etag:
                        headers["If-Match"] = self.etag
                    self.response = urllib.request.urlopen(urllib.request.Request(self.url, headers=headers), timeout=60)
                    observed = _response_headers(self.response, self.url, self.position, self.size - 1, self.size)
                    if self.etag and observed != self.etag:
                        raise DonorError("Archive ETag changed during stream")
                try:
                    data = self.response.read(count)
                except http.client.IncompleteRead as exc:
                    data = exc.partial
                    self.retry_events.append({"offset": self.position + len(data), "attempt": 1,
                                              "error": "IncompleteRead; reconnect on next read"})
                    self.close()
                if not data or len(data) > count:
                    raise OSError("Short or overlong package response")
                self.position += len(data)
                return data
            except (OSError, urllib.error.URLError, http.client.HTTPException) as exc:
                self.close()
                if isinstance(exc, urllib.error.HTTPError) and exc.code not in (408, 429, 500, 502, 503, 504):
                    raise DonorError(f"Non-retryable archive HTTP status {exc.code}") from exc
                if attempt == self.retries:
                    raise DonorError(f"Transport retries exhausted at byte {self.position}") from exc
                event = {"offset": self.position, "attempt": attempt + 1, "error": str(exc)}
                self.retry_events.append(event)
                print(json.dumps({"transport_retry": event}), file=sys.stderr, flush=True)
                time.sleep(min(2 ** attempt, 10))
        raise DonorError("Unreachable transport state")


class ComponentWriter:
    """Route uncompressed byte intervals into strictly selected image files."""

    def __init__(self, output: Path, inspection: dict, selected: tuple[str, ...]):
        self.output = output
        self.expected = inspection
        self.member_size = inspection["update_bin"]["size"]
        self.selected = set(selected)
        self.prefix = bytearray()
        self.components = None
        self.position = 0
        self.index = 0
        self.current_file = None
        self.current_hash = None
        self.current_count = 0
        self.results = []

    def close(self):
        if self.current_file is not None:
            self.current_file.close()
            self.current_file = None

    def accept(self, data: bytes):
        if self.components is None:
            self.prefix.extend(data)
            if len(self.prefix) > MAX_HEADER + CHUNK:
                raise DonorError("Streaming header exceeds its bound")
            parsed = parse_components(self.prefix, self.member_size)
            if parsed is None:
                return
            components, offset = parsed
            if hashlib.sha256(self.prefix[:offset]).hexdigest() != self.expected["component_header_sha256"]:
                raise DonorError("Component header changed since inspection")
            self.components = components
            self.position = offset
            buffered = bytes(self.prefix[offset:])
            self.prefix.clear()
            self._route(buffered)
        else:
            self._route(data)

    def _finish_component(self, component: Component):
        if component.name in self.selected:
            self.close()
            actual = self.current_hash.hexdigest()
            if self.current_count != component.size or actual != component.sha256:
                raise DonorError(f"Component SHA-256/length mismatch: {component.name}")
            self.results.append({"name": component.name, "bytes": component.size, "sha256": actual,
                                 "component_sha256_verified": True, "path": component.name + ".img"})
            print(json.dumps({"component_verified": self.results[-1]}), flush=True)
            self.current_hash = None
            self.current_count = 0

    def _route(self, data: bytes):
        cursor = 0
        while cursor < len(data):
            if self.index >= len(self.components):
                raise DonorError("Uncompressed bytes exceed the component table")
            component = self.components[self.index]
            end = component.offset + component.size
            if self.position == end:
                self._finish_component(component)
                self.index += 1
                continue
            count = min(len(data) - cursor, end - self.position)
            if count < 0 or self.position < component.offset:
                raise DonorError("Invalid component interval")
            if component.name in self.selected:
                if self.current_file is None:
                    if component.kind != 0 or component.original_size not in (0, component.size):
                        raise DonorError("Selected component is not an uncompressed image")
                    self.current_file = (self.output / (component.name + ".img.part")).open("xb")
                    self.current_hash = hashlib.sha256()
                block = data[cursor:cursor + count]
                self.current_file.write(block)
                self.current_hash.update(block)
                self.current_count += count
            self.position += count
            cursor += count
            if self.position == end:
                self._finish_component(component)
                self.index += 1

    def finish(self):
        self.close()
        if self.components is None or self.position != self.member_size:
            raise DonorError("Incomplete component stream")
        if {item["name"] for item in self.results} != self.selected:
            raise DonorError("Selected component set was not fully extracted")

    def publish(self):
        for result in self.results:
            partial = self.output / (result["path"] + ".part")
            final = self.output / result["path"]
            if final.exists() or final.is_symlink():
                raise DonorError("A final image name already exists")
            # The newly owned private output directory is not shared with other
            # writers. Rename keeps peak storage constant on Android hosts that
            # do not expose os.link().
            partial.rename(final)


def extract(inspection: dict, output: Path, expected_sha256: str,
            selected: tuple[str, ...] = DEFAULT_COMPONENTS,
            stream_factory=RangeStream) -> dict:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
        raise DonorError("Expected SHA-256 must contain exactly 64 hexadecimal characters")
    output = Path(output)
    components = {item["name"]: item for item in inspection["components"]}
    if not selected or len(set(selected)) != len(selected) or not set(selected) <= components.keys():
        raise DonorError("Requested component names are empty, duplicated, or absent")
    for name in selected:
        component = components[name]
        if component["kind"] != 0 or component["original_size"] not in (0, component["size"]):
            raise DonorError(f"Selected component {name} is not a raw image")
        if component["size"] <= 0 or component["sha256"] == "0" * 64:
            raise DonorError(f"Selected component {name} lacks a valid extent/digest")
    needed = sum(components[name]["size"] for name in selected)
    parent = output.parent
    parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(parent).free < needed + (512 << 20):
        raise DonorError("Insufficient free space for selected images plus 512 MiB reserve")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise DonorError("Output directory must be absent or empty; partial runs are never overwritten")
    output.mkdir(mode=0o700, exist_ok=True)
    writer = ComponentWriter(output, inspection, selected)
    source = stream_factory(inspection["url"], inspection["archive_bytes"], inspection.get("etag"))
    package_hash = hashlib.sha256()
    member = ZipMember(**inspection["update_bin"])
    decoder = zlib.decompressobj(-15)
    crc, expanded, consumed = 0, 0, 0
    report = {
        "schema": 1, "product": "HarmonyOS" if inspection["url"] == MATE60_URL else None,
        "major": 7 if inspection["url"] == MATE60_URL else None,
        "donor_model": "BRA-AL00" if inspection["url"] == MATE60_URL else "operator-selected; inspect metadata",
        "build_id": "BRA-LGRP1-CHN 207.0.0.111(SP10)" if inspection["url"] == MATE60_URL else None,
        "source": inspection["url"], "package_bytes": inspection["archive_bytes"],
        "package_sha256_advertised": expected_sha256.lower(),
        "package_sha256_computed": None, "package_sha256_verified": False,
        "zip_member_crc32_verified": False, "zip_member_size_verified": False,
        "signature_authenticity_verified": False, "firmware_executed": False,
        "harmonyos7_boot_verified": False, "full_package_retained": False,
        "inspection": inspection, "selected_components": list(selected),
        "status": "incomplete", "components": [],
    }
    progress_time = time.monotonic()

    def take(count):
        nonlocal consumed, progress_time
        block = source.read(count)
        if not block:
            raise DonorError("Unexpected package EOF")
        package_hash.update(block)
        consumed += len(block)
        now = time.monotonic()
        if now - progress_time >= 10:
            print(json.dumps({"package_bytes_received": consumed, "package_bytes_total": inspection["archive_bytes"],
                              "update_bin_bytes_expanded": expanded}), flush=True)
            progress_time = now
        return block

    def accept(block):
        nonlocal crc, expanded
        expanded += len(block)
        if expanded > member.size:
            raise DonorError("Deflate output exceeds the declared member size")
        crc = zlib.crc32(block, crc)
        writer.accept(block)

    try:
        while consumed < member.data_offset:
            take(min(CHUNK, member.data_offset - consumed))
        compressed_left = member.compressed_size
        while compressed_left:
            block = take(min(CHUNK, compressed_left))
            compressed_left -= len(block)
            pending = block
            while pending:
                before = len(pending)
                decoded = decoder.decompress(pending, CHUNK)
                pending = decoder.unconsumed_tail
                if decoder.unused_data:
                    raise DonorError("Deflate stream ends before declared compressed size")
                if decoded:
                    accept(decoded)
                if len(pending) == before and not decoded:
                    raise DonorError("Deflate decoder made no progress")
        while True:
            decoded = decoder.decompress(b"", CHUNK)
            if not decoded:
                break
            accept(decoded)
        if not decoder.eof or expanded != member.size:
            raise DonorError("Deflate/member-size verification failed")
        if crc & 0xffffffff != member.crc32:
            raise DonorError("ZIP member CRC32 verification failed")
        report["zip_member_crc32_verified"] = True
        report["zip_member_size_verified"] = True
        writer.finish()
        while consumed < inspection["archive_bytes"]:
            take(min(CHUNK, inspection["archive_bytes"] - consumed))
        actual = package_hash.hexdigest()
        report["package_sha256_computed"] = actual
        if actual != expected_sha256.lower():
            raise DonorError("Complete package SHA-256 differs from advertised digest")
        report["package_sha256_verified"] = True
        writer.publish()
        report["components"] = writer.results
        report["status"] = "verified-extraction"
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["components"] = writer.results
        raise
    finally:
        writer.close()
        source.close()
        report["received_package_bytes"] = consumed
        report["partial_package_sha256"] = package_hash.hexdigest()
        report["transport_retries"] = source.retry_events
        (output / "extraction-report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=MATE60_URL)
    parser.add_argument("--size", type=int, default=MATE60_SIZE)
    parser.add_argument("--sha256", default=MATE60_SHA256)
    parser.add_argument("--output", type=Path, default=Path("local/donor-mate60-hmos7"))
    parser.add_argument("--components", nargs="+", default=list(DEFAULT_COMPONENTS))
    parser.add_argument("--inspect-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        inspection = inspect_remote(args.url, args.size)
        if args.inspect_only:
            print(json.dumps(inspection, indent=2))
        else:
            report = extract(inspection, args.output, args.sha256, tuple(args.components))
            print(json.dumps({"status": report["status"], "output": str(args.output),
                              "package_sha256": report["package_sha256_computed"]}), flush=True)
    except (DonorError, OSError, ValueError, struct.error, zlib.error, urllib.error.URLError) as exc:
        print(f"donor stream failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
