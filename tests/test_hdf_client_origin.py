# SPDX-License-Identifier: MIT
"""Inactive client origin source candidate; real headers and host fixtures only."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

from test_hdf_stack import added_files
from test_hdf_reply_security import function
from test_hdf_event_queue import declaration

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / 'patches/hdf-events'
VNODE = 'drivers/hdf/framework/core/adapter/vnode/src/hdf_vnode_adapter.c'
DESCRIPTOR = 'drivers/hdf/inner_api/host/shared/hdf_device_desc.h'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class HdfClientOriginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shlex.split(os.environ.get('CC', 'cc'))
        if not compiler or not shutil.which(compiler[0]) or not shutil.which('git'):
            raise unittest.SkipTest('Host C compiler and git required; kernel runtime unverified')
        cls.manifest = json.loads((DIRECTORY / 'origin-manifest.json').read_text())
        active = ROOT / cls.manifest['base_active_patch']
        if sha(active) != cls.manifest['base_active_patch_sha256']:
            raise AssertionError('Origin candidate requires explicit active-stack rebase')
        if sha(DIRECTORY / cls.manifest['patch']) != cls.manifest['sha256']:
            raise AssertionError('Origin patch digest drift')
        if sha(DIRECTORY / cls.manifest['host_harness']) != cls.manifest['host_harness_sha256']:
            raise AssertionError('Origin host fixture digest drift')
        if sha(DIRECTORY / cls.manifest['source_audit']) != cls.manifest['source_audit_sha256']:
            raise AssertionError('Origin source inventory digest drift')
        cls.audit = json.loads((DIRECTORY / cls.manifest['source_audit']).read_text())
        cls.files = {name: data for name, data in added_files(active.read_text()).items()
                     if name.startswith('drivers/hdf/')}
        cls.temporary = tempfile.TemporaryDirectory(prefix='inactive-hdf-client-origin-')
        cls.addClassCleanup(cls.temporary.cleanup)
        tree = Path(cls.temporary.name)
        cls.tree = tree
        for name, data in cls.files.items():
            target = tree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        # Explicit anchoring prevents git discovering a parent repository and
        # silently treating patch paths as outside a nested working directory.
        subprocess.run(['git', 'init', '-q', str(tree)], check=True, capture_output=True)
        patches = [(ROOT / item['path'], item['sha256'])
                   for item in cls.manifest['prerequisite_patches']]
        patches.append((DIRECTORY / cls.manifest['patch'], cls.manifest['sha256']))
        for path, expected in patches:
            if sha(path) != expected:
                raise AssertionError('Origin prerequisite patch digest drift: ' + str(path))
            for options in (['--check'], []):
                result = subprocess.run(['git', '-C', str(tree), 'apply', *options,
                                         '--whitespace=error-all', str(path)],
                                        text=True, capture_output=True, timeout=15)
                if result.returncode:
                    raise AssertionError('Exact origin candidate application failed:\n' + result.stderr)
        for item in cls.manifest['files']:
            if sha(tree / item['path']) != item['after_sha256']:
                raise AssertionError('Origin readback differs: ' + item['path'])
        cls.after = (tree / VNODE).read_text()
        cls.header = (tree / DESCRIPTOR).read_text()
        layouts = declaration(cls.after, 'enum', 'HdfVNodeClientStatus')
        layouts += declaration(cls.after, 'struct', 'HdfVNodeAdapterClient')
        layouts += declaration(cls.after, 'struct', 'HdfIoServiceKClient')
        names = ('HdfKIoServiceDispatch', 'HdfHdfIoServiceKClientInstance',
                 'HdfIoServiceAdapterRecycle', 'HdfNewVNodeAdapterClient',
                 'HdfDestoryVNodeAdapterClient', 'HdfVNodeAdapterOpen',
                 'HdfVNodeAdapterClose', 'HdfDeviceSendEventToClient',
                 'HdfDeviceSendEventToClientTracked')
        actual = '\n'.join(function(cls.after, name) for name in names)
        fixture = (DIRECTORY / cls.manifest['host_harness']).read_text()
        harness = tree / 'origin.c'
        harness.write_text(fixture.replace('/* IMPORTED_LAYOUTS */', layouts)
                           .replace('/* IMPORTED_FUNCTIONS */', actual))
        includes = sorted({str(path.parent) for path in (tree / 'drivers/hdf').rglob('*.h')})
        cls.executable = tree / 'origin'
        result = subprocess.run(compiler + ['-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
                                            '-Wmisleading-indentation',
                                            *['-I' + name for name in includes], str(harness),
                                            '-o', str(cls.executable)],
                                text=True, capture_output=True, timeout=60)
        if result.returncode:
            raise AssertionError('Actual origin constructors/header failed host compile:\n' + result.stderr)

    def run_case(self, name):
        result = subprocess.run([str(self.executable), name], text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, name + ': ' + result.stderr)
        self.assertIn('host fixtures; no kernel execution', result.stdout)

    def test_kernel_constructor_sets_origin_before_open_and_recycles(self):
        self.run_case('kernel-success')

    def test_kernel_open_rejection_frees_exact_allocation(self):
        self.run_case('kernel-failure')

    def test_vnode_constructor_sets_origin_and_preserves_direct_send_route(self):
        self.run_case('vnode-success')

    def test_vnode_open_failure_detaches_file_list_and_destroys_all_client_mutexes(self):
        self.run_case('vnode-failure')

    def test_constructor_allocation_and_all_three_mutex_failures_unwind(self):
        self.run_case('allocation-failures')

    def test_unknown_kernel_and_other_origins_rejected_before_vnode_container_access(self):
        self.run_case('unsupported')

    def test_invalid_parameters_preserve_null_tracked_result(self):
        self.run_case('parameters')

    def test_source_inventory_has_only_two_framework_client_storage_sites(self):
        # Audit observations cover every imported C/H file, not external
        # out-of-tree consumers or arbitrary typedefs in unselected sources.
        storage = []
        for name, data in sorted(self.files.items()):
            if not name.endswith(('.c', '.h')):
                continue
            for match in re.finditer(r'\bstruct\s+HdfDeviceIoClient\s+([A-Za-z_]\w*)\s*;', data.decode()):
                storage.append((name, match.group(1)))
            self.assertNotRegex(data.decode(), r'typedef\s+struct\s+HdfDeviceIoClient\b')
            self.assertNotRegex(data.decode(), r'sizeof\s*\(\s*struct\s+HdfDeviceIoClient\s*\)')
        self.assertEqual(storage, [(VNODE, 'ioServiceClient'), (VNODE, 'client')])
        self.assertEqual(self.audit['imported_files'], len(self.files))
        self.assertEqual(self.audit['c_and_header_files_scanned'],
                         sum(name.endswith(('.c', '.h')) for name in self.files))
        self.assertEqual([(item['path'], item['field']) for item in self.audit['concrete_storage_sites']],
                         storage)
        self.assertEqual(self.after.count('transport = HDF_DEVICE_IO_CLIENT_TRANSPORT_VNODE;'), 1)
        self.assertEqual(self.after.count('transport = HDF_DEVICE_IO_CLIENT_TRANSPORT_KERNEL;'), 1)

    def test_existing_wire_headers_and_other_imported_files_stay_identical(self):
        changed = {item['path'] for item in self.manifest['files']}
        for name, original in self.files.items():
            if name not in changed:
                self.assertEqual((self.tree / name).read_bytes(), original, name)
        self.assertEqual(self.manifest['source_abi_change']['aarch64_before_bytes'], 16)
        self.assertEqual(self.manifest['source_abi_change']['aarch64_after_bytes'], 24)
        self.assertTrue(self.manifest['source_abi_change']['requires_all_kernel_hdf_consumers_rebuilt'])
        self.assertFalse(self.manifest['ioctl_or_sbuf_wire_modified'])
        self.assertFalse(self.manifest['active_series_modified'])
        self.assertFalse(self.manifest['kernel_compile_verified'])
        self.assertFalse(self.manifest['kernel_runtime_verified'])


if __name__ == '__main__':
    unittest.main()
