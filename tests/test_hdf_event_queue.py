# SPDX-License-Identifier: MIT
"""Apply the INACTIVE storage patch in a temporary tree; run exact C functions.

Host pthread/SBuf/copy fixtures do not execute a kernel, device or PM operation.
The candidate is never written into the active Linux series or source mirror.
"""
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

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / 'patches/hdf-events'
VNODE = 'drivers/hdf/framework/core/adapter/vnode/src/hdf_vnode_adapter.c'


def declaration(source, kind, name):
    matches = re.findall(r'^' + kind + r' ' + name + r' \{\n.*?^\};', source, re.M | re.S)
    if len(matches) != 1:
        raise ValueError('Expected one actual declaration: ' + name)
    return matches[0] + '\n'


class HdfEventQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shlex.split(os.environ.get('CC', 'cc'))
        if not compiler or shutil.which(compiler[0]) is None or shutil.which('git') is None:
            raise unittest.SkipTest('Host C compiler and git required; kernel runtime remains unverified')
        cls.manifest = json.loads((CANDIDATE / 'source-manifest.json').read_text())
        patch = CANDIDATE / cls.manifest['patch']
        if hashlib.sha256(patch.read_bytes()).hexdigest() != cls.manifest['sha256']:
            raise AssertionError('Inactive event patch digest drift')
        active = ROOT / cls.manifest['base_active_patch']
        if hashlib.sha256(active.read_bytes()).hexdigest() != cls.manifest['base_active_patch_sha256']:
            raise AssertionError('Inactive event patch needs explicit rebase onto changed active stack')
        cls.files = added_files(active.read_text())
        cls.before = cls.files[VNODE].decode()
        cls.temporary = tempfile.TemporaryDirectory(prefix='inactive-hdf-event-queue-')
        cls.addClassCleanup(cls.temporary.cleanup)
        tree = Path(cls.temporary.name)
        target = tree / VNODE
        target.parent.mkdir(parents=True)
        target.write_bytes(cls.files[VNODE])
        for arguments in (['--check'], []):
            result = subprocess.run(['git', 'apply', *arguments, str(patch)], cwd=tree,
                                    text=True, capture_output=True, timeout=15)
            if result.returncode:
                raise AssertionError('Inactive patch failed temporary application:\n' + result.stderr)
        cls.after = target.read_text()
        record = cls.manifest['files'][0]
        if hashlib.sha256(cls.before.encode()).hexdigest() != record['before_sha256']:
            raise AssertionError('Candidate source base differs')
        if hashlib.sha256(cls.after.encode()).hexdigest() != record['after_sha256']:
            raise AssertionError('Candidate source readback differs')
        for name in ('hdf_dlist.h', 'hdf_base.h'):
            (tree / name).write_bytes(cls.files['drivers/hdf/inner_api/utils/' + name])
        (tree / 'hdf_types.h').write_text(
            '#include <stdbool.h>\n#include <stddef.h>\n#include <stdint.h>\n')
        layouts = declaration(cls.after, 'enum', 'HdfVNodeClientStatus')
        layouts += declaration(cls.after, 'struct', 'HdfVNodeAdapterClient')
        layouts += declaration(cls.files['drivers/hdf/framework/core/adapter/vnode/include/'
                                        'hdf_vnode_adapter.h'].decode(), 'struct', 'HdfDevEvent')
        layouts += declaration(cls.files['drivers/hdf/inner_api/core/hdf_io_service.h'].decode(),
                               'struct', 'HdfWriteReadBuf')
        names = ('HdfSbufCopyToUser', 'DevEventFree', 'EventDataProcess',
                 'HdfVnodeReleaseOwnedEvent', 'ReadDeviceEventInEventQueue',
                 'HdfVNodeAdapterReadDevEvent', 'VNodeAdapterSendDevEventToClient',
                 'HdfVNodeAdapterSendDevEvent', 'HdfVNodeAdapterSendDevEventNoLock',
                 'HdfVNodeAdapterClientStartListening', 'HdfVnodeStopEventQueue',
                 'HdfVNodeAdapterClientStopListening', 'HdfVNodeAdapterClientExitListening',
                 'HdfVNodeAdapterClientWakeup', 'HdfNewVNodeAdapterClient',
                 'HdfDestoryVNodeAdapterClient', 'HdfVNodeAdapterPoll',
                 'HdfDeviceSendEventToClient')
        actual = '\n'.join(function(cls.after, name) for name in names)
        fixture = (CANDIDATE / 'host-queue-harness.c').read_text()
        harness = tree / 'queue.c'
        harness.write_text(fixture.replace('/* IMPORTED_LAYOUTS */', layouts)
                           .replace('/* IMPORTED_FUNCTIONS */', actual))
        cls.executable = tree / 'queue'
        result = subprocess.run(compiler + ['-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
                                            '-pthread', '-I' + str(tree), str(harness),
                                            '-o', str(cls.executable)],
                                text=True, capture_output=True, timeout=60)
        if result.returncode:
            raise AssertionError('Actual candidate functions failed strict host compile:\n' + result.stderr)

    def run_case(self, name):
        result = subprocess.run([str(self.executable), name], text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, name + ': ' + result.stderr)
        self.assertIn('no kernel execution', result.stdout)

    def test_exact_wire_errors_and_short_read_retry(self):
        self.run_case('wire')

    def test_payload_and_descriptor_copy_failures_retain_head(self):
        self.run_case('copy-errors')

    def test_reservation_does_not_publish_before_clone_finishes(self):
        self.run_case('publication')

    def test_stop_restart_cancels_unpublished_producer(self):
        self.run_case('producer-epoch')

    def test_failed_reader_cannot_requeue_after_stop_restart(self):
        self.run_case('read-epoch-error')

    def test_successful_reader_survives_stop_without_freeing_its_event(self):
        self.run_case('read-epoch-success')

    def test_two_readers_serialize_and_failed_head_precedes_later_events(self):
        self.run_case('serialized-retry')

    def test_capacity_overflow_stop_restart_and_allocation_accounting(self):
        self.run_case('capacity')

    def test_retired_allocations_still_reserve_capacity(self):
        self.run_case('retired-capacity')

    def test_capacity_drop_cannot_free_reader_owned_head(self):
        self.run_case('pinned-capacity')

    def test_allocation_clone_mutex_failures_and_capacity_bounds(self):
        self.run_case('allocation-errors')

    def test_final_close_waits_out_existing_reader_ownership(self):
        self.run_case('close-reader')

    def test_both_send_paths_share_storage_and_stop_exit_close_drain(self):
        self.run_case('paths-poll')

    def test_public_event_copy_contract_function_is_byte_identical(self):
        self.assertEqual(function(self.before, 'EventDataProcess'),
                         function(self.after, 'EventDataProcess'))
        self.assertEqual(function(self.before, 'HdfSbufCopyToUser'),
                         function(self.after, 'HdfSbufCopyToUser'))
        self.assertNotIn('eventRingBuffer', self.after)
        self.assertNotIn('readCursor', self.after)
        self.assertFalse(self.manifest['active_series_modified'])
        self.assertFalse(self.manifest['kernel_runtime_verified'])


class HdfEventDeliveryTests(unittest.TestCase):
    """Apply 0001+0002 only in a temporary tree; compile actual receipt code."""
    @classmethod
    def setUpClass(cls):
        compiler = shlex.split(os.environ.get('CC', 'cc'))
        if not compiler or shutil.which(compiler[0]) is None or shutil.which('git') is None:
            raise unittest.SkipTest('Host C compiler and git required; receipt kernel runtime unverified')
        cls.record = json.loads((CANDIDATE / 'receipt-manifest.json').read_text())
        active = ROOT / cls.record['base_active_patch']
        if hashlib.sha256(active.read_bytes()).hexdigest() != cls.record['base_active_patch_sha256']:
            raise AssertionError('Receipt candidate needs explicit active-stack rebase')
        for key, digest_key in (('patch', 'sha256'), ('prerequisite_patch', 'prerequisite_sha256'),
                                ('host_harness', 'host_harness_sha256')):
            if hashlib.sha256((CANDIDATE / cls.record[key]).read_bytes()).hexdigest() != cls.record[digest_key]:
                raise AssertionError('Receipt candidate input digest drift: ' + key)
        cls.files = added_files(active.read_text())
        cls.temporary = tempfile.TemporaryDirectory(prefix='inactive-hdf-receipt-')
        cls.addClassCleanup(cls.temporary.cleanup)
        tree = Path(cls.temporary.name)
        target = tree / VNODE
        target.parent.mkdir(parents=True)
        target.write_bytes(cls.files[VNODE])
        for name in (cls.record['prerequisite_patch'], cls.record['patch']):
            for flags in (['--check'], []):
                result = subprocess.run(['git', 'apply', *flags, str(CANDIDATE / name)], cwd=tree,
                                        text=True, capture_output=True, timeout=15)
                if result.returncode:
                    raise AssertionError('Receipt candidate temporary application failed:\n' + result.stderr)
            if name == cls.record['prerequisite_patch']:
                cls.storage_source = target.read_text()
        cls.after = target.read_text()
        for record in cls.record['files']:
            if hashlib.sha256((tree / record['path']).read_bytes()).hexdigest() != record['after_sha256']:
                raise AssertionError('Receipt candidate readback digest differs: ' + record['path'])
        if hashlib.sha256(cls.storage_source.encode()).hexdigest() != cls.record['files'][0]['before_sha256']:
            raise AssertionError('Receipt candidate storage prerequisite differs')
        for name in ('hdf_dlist.h', 'hdf_base.h'):
            (tree / name).write_bytes(cls.files['drivers/hdf/inner_api/utils/' + name])
        (tree / 'hdf_types.h').write_text('#include <stdbool.h>\n#include <stddef.h>\n#include <stdint.h>\n')
        header_path = 'drivers/hdf/inner_api/host/shared/hdf_event_delivery.h'
        cls.header = (tree / header_path).read_text()
        (tree / 'hdf_event_delivery.h').write_text(cls.header)
        layouts = declaration(cls.after, 'enum', 'HdfVNodeClientStatus')
        layouts += declaration(cls.files['drivers/hdf/framework/core/adapter/vnode/include/'
                                         'hdf_vnode_adapter.h'].decode(), 'struct', 'HdfDevEvent')
        layouts += declaration(cls.files['drivers/hdf/inner_api/core/hdf_io_service.h'].decode(),
                               'struct', 'HdfWriteReadBuf')
        for name in ('HdfEventDeliveryEpoch', 'HdfEventDelivery', 'HdfVnodeOwnedEvent', 'HdfVNodeAdapterClient'):
            layouts += declaration(cls.after, 'struct', name)
        names = ('HdfVnodeNewDeliveryEpoch', 'HdfVnodeDeliveryEpochPut', 'HdfVnodeNewDelivery',
                 'HdfEventDeliveryQuery', 'HdfEventDeliveryPut', 'HdfVnodeCancelDeliveryEpoch',
                 'HdfVnodeFinishDelivery', 'HdfSbufCopyToUser', 'DevEventFree', 'EventDataProcess',
                 'HdfVnodeReleaseOwnedEvent', 'ReadDeviceEventInEventQueue',
                 'HdfVNodeAdapterReadDevEvent', 'VNodeAdapterSendDevEventToClientTracked',
                 'VNodeAdapterSendDevEventToClient', 'HdfVNodeAdapterSendDevEvent',
                 'HdfVNodeAdapterSendDevEventNoLock', 'HdfVNodeAdapterClientStartListening',
                 'HdfVnodeStopEventQueue', 'HdfVNodeAdapterClientStopListening',
                 'HdfVNodeAdapterClientExitListening', 'HdfVNodeAdapterClientWakeup',
                 'HdfNewVNodeAdapterClient', 'HdfDestoryVNodeAdapterClient', 'HdfVNodeAdapterPoll',
                 'HdfDeviceSendEventToClient', 'HdfDeviceSendEventToClientTracked')
        actual = '\n'.join(function(cls.after, name) for name in names)
        fixture = (CANDIDATE / cls.record['host_harness']).read_text()
        harness = tree / 'receipt.c'
        harness.write_text(fixture.replace('/* IMPORTED_LAYOUTS */', layouts)
                           .replace('/* IMPORTED_FUNCTIONS */', actual))
        cls.executable = tree / 'receipt'
        result = subprocess.run(compiler + ['-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
                                            '-pthread', '-I' + str(tree), str(harness),
                                            '-o', str(cls.executable)],
                                text=True, capture_output=True, timeout=60)
        if result.returncode:
            raise AssertionError('Actual receipt candidate failed strict host compile:\n' + result.stderr)

    def run_case(self, name):
        result = subprocess.run([str(self.executable), name], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, name + ': ' + result.stderr)
        self.assertIn('no kernel execution', result.stdout)

    def test_tracked_acceptance_consumption_and_query_after_client_free(self):
        self.run_case('states')

    def test_short_buffer_and_copy_errors_keep_receipt_queued(self):
        self.run_case('copy-errors')

    def test_queued_receipts_stop_exit_close_and_fresh_epoch(self):
        self.run_case('cancel-queued')

    def test_consumed_but_unacknowledged_receipts_cancel_on_stop_exit_close(self):
        self.run_case('cancel-consumed')

    def test_overflow_marks_only_dropped_receipt_and_preserves_reason(self):
        self.run_case('overflow')

    def test_unpublished_tracked_producer_cancels_to_nodata_null(self):
        self.run_case('producer-cancel')

    def test_failed_reader_cannot_restore_receipt_after_stop_restart(self):
        self.run_case('read-cancel-error')

    def test_successful_copy_after_stop_stays_cancelled(self):
        self.run_case('read-cancel-success')

    def test_frame_clone_epoch_receipt_failures_release_every_reference(self):
        self.run_case('allocation-errors')

    def test_sender_may_release_receipt_before_event_consumption(self):
        self.run_case('early-put')

    def test_null_put_invalid_params_and_legacy_ignored_result(self):
        self.run_case('contracts')

    def test_query_runs_during_and_after_client_free_with_owned_reference(self):
        self.run_case('query-close')

    def test_public_wire_copy_contract_unchanged_and_no_activation(self):
        for name in ('EventDataProcess', 'HdfSbufCopyToUser'):
            self.assertEqual(function(self.storage_source, name), function(self.after, name))
        self.assertIn('struct HdfEventDelivery;', self.header)
        self.assertIn('Put(NULL) is harmless', self.header)
        self.assertFalse(self.record['callbacks'])
        self.assertFalse(self.record['public_wire_modified'])
        self.assertFalse(self.record['active_series_modified'])
        self.assertFalse(self.record['kernel_runtime_verified'])


if __name__ == '__main__':
    unittest.main()
