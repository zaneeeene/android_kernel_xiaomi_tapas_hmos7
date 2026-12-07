#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Prepare/verify the exact two-file PDR provider extension; never compile it.

Only checked ACK or timer-adjusted reconstructed-SoC source bytes are accepted.
A source receipt establishes local consistency, not authenticated Git/build
causality, export CRC closure, concurrent teardown or physical runtime.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / 'patches/pdr'
MANIFEST = 'manifest.json'
FILES = ('drivers/soc/qcom/pdr_interface.c', 'include/linux/soc/qcom/pdr.h')
SCOPE = 'qcom-pdr-two-file-provider-source-preparation-only'
DEFAULT_RECEIPT = '.hmos-pdr-source.json'
IDENTITIES = {
    'ack': {'repository': 'https://android.googlesource.com/kernel/common',
            'base_commit': 'ff4a6c3bb0f471a9dd186293a47b62c83829b97d'},
    'soc': {'repository': 'https://github.com/OnePlusOSS/android_kernel_oneplus_sm8850.git',
            'base_commit': 'fc30e54174d254ff7f33622a9278e4435f6718d2',
            'reconstructed_tree': '3ddaf72a978d520b5ce6aa5e25d5a21d13f9787f',
            'integration_patch_sha256': 'b4d31f36754a27a8532117dcd092d00dac3eb8dc01a287dffc2b1c0f08fd2134'},
}
PINNED_BEFORE = {
    'ack': {
        FILES[0]: {'bytes': 18549, 'sha256': 'a82c5f1b128ee6d479fa2c905c87b89f30a8f19f0482a2de5683c0ae4706dc4e'},
        FILES[1]: {'bytes': 845, 'sha256': 'edc64a8952cd8214eb6f1acef75e37eeb3f8da9488232f284e3dc1b52799a771'}},
    'soc': {
        FILES[0]: {'bytes': 19810, 'sha256': 'e24ad850eafd0f02e9fc2432d37f6cf1ff21a6d8f91b2a70dc7491284531862b'},
        FILES[1]: {'bytes': 1443, 'sha256': 'c22d07ba760219be375705517617d6321fa0b83c1f1f1bc32db6fbc1ee04937d'}},
}
UNVERIFIED = {'git_head_inspected': False, 'complete_source_tree_identity_verified': False,
              'kernel_compile_verified': False, 'module_crc_closure_verified': False,
              'concurrent_lifetime_verified': False, 'physical_runtime_verified': False,
              'commercial_harmonyos7_compatibility_verified': False,
              'external_authentication_performed': False}


def regular(path, limit=1 << 20):
    path = Path(path).absolute()
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError('Expected a bounded single-link regular file: ' + str(path))
    return path


def directory(path):
    path = Path(path).absolute()
    if path.is_symlink() or not path.is_dir():
        raise ValueError('Expected an explicit nonsymlink directory: ' + str(path))
    return path.resolve()


def digest(path):
    return hashlib.sha256(regular(path).read_bytes()).hexdigest()


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key: ' + key)
        result[key] = value
    return result


def read_json(path):
    return json.loads(regular(path, 256 << 10).read_text(), object_pairs_hook=no_duplicate_keys)


def child_file(root, name):
    path = root
    for part in name.split('/'):
        path = path / part
        if path.is_symlink():
            raise ValueError('Refusing a symlink source component: ' + str(path))
    return regular(path)


def observed_files(root):
    """Read every allowed file completely; never infer a missing member."""
    return {name: {'bytes': (path := child_file(root, name)).stat().st_size,
                   'sha256': hashlib.sha256(path.read_bytes()).hexdigest()} for name in FILES}


def validate_patch_paths(text):
    """Permit only same-path text changes to both existing regular files."""
    starts = re.findall(r'^diff --git a/(\S+) b/(\S+)$', text, re.M)
    if starts != [(name, name) for name in FILES]:
        raise ValueError('PDR patch must change exactly both allowed files in order')
    before = re.findall(r'^--- (.+)$', text, re.M)
    after = re.findall(r'^\+\+\+ (.+)$', text, re.M)
    if before != ['a/' + name for name in FILES] or after != ['b/' + name for name in FILES]:
        raise ValueError('PDR patch has an unsafe/omitted file header')
    for line in text.splitlines():
        if line.startswith(('new file mode ', 'deleted file mode ', 'old mode ', 'new mode ',
                            'rename ', 'copy ', 'similarity index ', 'dissimilarity index ',
                            'Binary files ', 'GIT binary patch')):
            raise ValueError('PDR patch cannot create/delete/rename/change mode or binary files')
    if text.count('diff --git ') != 2 or '\x00' in text:
        raise ValueError('Unexpected additional or malformed PDR patch content')


def load_manifest(manifest_root=SPEC):
    root = directory(manifest_root)
    record = read_json(root / MANIFEST)
    if (record.get('schema') != 1 or record.get('port') != 'qcom-pdr-service-subscription-6.18'
            or record.get('allowed_files') != list(FILES)
            or set(record.get('providers', {})) != set(IDENTITIES)):
        raise ValueError('PDR manifest must declare the exact two providers and complete two-file scope')
    for claim in ('kernel_compile_verified', 'module_crc_closure_verified', 'physical_runtime_verified'):
        if record.get(claim) is not False:
            raise ValueError('PDR source manifest cannot claim kernel build or runtime: ' + claim)
    review = record.get('preparation_review_snapshot', {})
    if (review.get('host_source_contract_checks') != 13 or review.get('host_source_contract_checks_passed') is not True
            or not isinstance(review.get('limitations'), list) or not review['limitations']):
        raise ValueError('Missing bounded source-review snapshot and inherited limitations')
    for provider, expected in IDENTITIES.items():
        item = record['providers'][provider]
        if item.get('source_identity') != expected or item.get('before') != PINNED_BEFORE[provider]:
            raise ValueError('PDR provider source identity/preimage differs from pinned bytes: ' + provider)
        for version in ('before', 'after'):
            files = item.get(version, {})
            if set(files) != set(FILES):
                raise ValueError('PDR manifest file map must cover exactly both files: ' + provider)
            for value in files.values():
                if (set(value) != {'bytes', 'sha256'} or type(value.get('bytes')) is not int
                        or not 0 < value['bytes'] <= 1 << 20
                        or not re.fullmatch('[0-9a-f]{64}', value.get('sha256', ''))):
                    raise ValueError('Invalid PDR file size or checksum: ' + provider)
        patch = item.get('patch', {})
        name = patch.get('path', '')
        if (set(patch) != {'path', 'sha256'}
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*\.patch', name)
                or not re.fullmatch('[0-9a-f]{64}', patch.get('sha256', ''))
                or digest(root / name) != patch['sha256']):
            raise ValueError('Invalid PDR patch name/checksum: ' + provider)
        validate_patch_paths((root / name).read_text())
    return record, digest(root / MANIFEST)


def receipt_path(source_root, receipt, manifest_root):
    target = Path(receipt).absolute() if receipt is not None else source_root / DEFAULT_RECEIPT
    if target.is_symlink() or not target.parent.is_dir() or target.parent.is_symlink():
        raise ValueError('PDR receipt needs an existing nonsymlink parent and regular destination')
    target = target.parent.resolve() / target.name
    if target in [source_root / name for name in FILES] or target.is_relative_to(manifest_root):
        raise ValueError('PDR receipt cannot replace provider source or manifest inputs')
    if target.exists():
        regular(target, 256 << 10)
    return target


def expected_receipt(provider, record, identity):
    item = record['providers'][provider]
    return {'schema': 1, 'scope': SCOPE, 'status': 'prepared-source-only', 'provider': provider,
            'manifest_sha256': identity, 'preparation_tool_sha256': digest(Path(__file__)),
            'source_identity': item['source_identity'],
            'source_identity_scope': 'complete selected C/header bytes; neither Git HEAD nor whole tree verified',
            'patch': item['patch'], 'verified_before_files': item['before'],
            'verified_after_files': item['after'], 'allowed_files': list(FILES),
            'complete_allowed_file_set_verified': True,
            'patch_application': 'strict actual git apply with isolated temporary metadata and exact readbacks',
            'preparation_review_snapshot': record['preparation_review_snapshot'], **UNVERIFIED}


def check_receipt(path, expected):
    # Python equality equates True with 1 and False with 0. Keep JSON types
    # exact as well as values, while allowing insignificant whitespace/order.
    canonical = lambda value: json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    if canonical(read_json(path)) != canonical(expected):
        raise ValueError('PDR receipt differs from the exact current manifest/provider/source-scoped record')


def isolated_apply(root, patch):
    """Do not let Git discover an ignored parent or use caller Git metadata."""
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ATTR_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0')
    with tempfile.TemporaryDirectory(prefix='.pdr-patch-git-', dir=root.parent) as temporary:
        subprocess.run(['git', '-c', 'init.defaultBranch=pdr-source-prep', 'init', '-q', '--template=', temporary],
                       check=True, capture_output=True, env=env, timeout=30)
        command = ['git', '--git-dir=' + str(Path(temporary) / '.git'),
                   '--work-tree=' + str(root), 'apply']
        for flags in (['--check'], []):
            outcome = subprocess.run(command + flags + ['--whitespace=error-all', '--', str(patch)],
                                     cwd=root, check=True, capture_output=True, text=True, env=env, timeout=30)
            if outcome.stdout or outcome.stderr:
                raise ValueError('Unexpected PDR patch application diagnostics')


def publish_receipt(path, value):
    """Create exclusively; a partial I/O failure cannot verify as a receipt.

    os.link is unavailable in Android/Termux Python, so do not rely on hard-link
    publication. No existing destination is overwritten. A failed write remains
    visibly incomplete and fails subsequent exact-record validation.
    """
    payload = json.dumps(value, indent=2, sort_keys=True) + '\n'
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def verify_source(provider, source_root, receipt=None, manifest_root=SPEC):
    root, manifest_root = directory(source_root), directory(manifest_root)
    record, identity = load_manifest(manifest_root)
    if provider not in record['providers']:
        raise ValueError('Unknown PDR provider: ' + str(provider))
    target = receipt_path(root, receipt, manifest_root)
    expected = expected_receipt(provider, record, identity)
    if observed_files(root) != record['providers'][provider]['after']:
        raise ValueError('PDR source does not match both complete postimage files')
    check_receipt(target, expected)
    return expected


def prepare(provider, source_root, receipt=None, manifest_root=SPEC):
    root, manifest_root = directory(source_root), directory(manifest_root)
    record, identity = load_manifest(manifest_root)
    if provider not in record['providers']:
        raise ValueError('Unknown PDR provider: ' + str(provider))
    target = receipt_path(root, receipt, manifest_root)
    expected = expected_receipt(provider, record, identity)
    actual = observed_files(root)
    if actual == record['providers'][provider]['after']:
        # Do not adopt somebody else's postimage by merely minting a receipt.
        check_receipt(target, expected)
        return expected
    if actual != record['providers'][provider]['before']:
        raise ValueError('PDR source is unknown, mixed or drifted; both complete preimages are required')
    existed = target.exists()
    if existed:
        check_receipt(target, expected)  # Own current receipt left after a reset is recognizable.
    patch = manifest_root / record['providers'][provider]['patch']['path']
    isolated_apply(root, patch)
    if observed_files(root) != record['providers'][provider]['after']:
        raise ValueError('PDR patch did not produce both complete expected postimages; no new receipt published')
    if not existed:
        publish_receipt(target, expected)
    # Re-read actual bytes and the stored receipt after any write.
    return verify_source(provider, root, target, manifest_root)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    for name in ('prepare', 'verify-source'):
        action = actions.add_parser(name)
        action.add_argument('--provider', required=True, choices=sorted(IDENTITIES))
        action.add_argument('--source-root', required=True, type=Path)
        action.add_argument('--receipt', type=Path)
        action.add_argument('--manifest-root', type=Path, default=SPEC)
    args = parser.parse_args(argv)
    try:
        operation = prepare if args.action == 'prepare' else verify_source
        result = operation(args.provider, args.source_root, args.receipt, args.manifest_root)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print('PDR source preparation failed: ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
