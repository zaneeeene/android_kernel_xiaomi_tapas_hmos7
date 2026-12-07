# HDF event source-layer review references

The three source layers here were prepared and tested separately. The active
opt-in Linux series now uses checksum-identical copies as patches 0005–0007;
see `docs/hdf-event-integration.md` and
`patches/linux-6.18/hdf-events-integration.json`. Per-layer manifests retain
their preparation-stage inactive/active_series_modified=false fields; these
are review snapshots, not the current build selection. A fresh kernel build
and runtime test of the expanded stack remain required.

`0001-vnode-owned-event-queue.patch` is an optional follow-on to the exact HDF
source in Linux-series patch 0003 identified by `source-manifest.json`. It is
stored here as a review reference. The build applies its active copy only in
the complete recorded series. Layer tests use isolated validation trees.

The candidate changes only vnode event storage. It preserves the public ioctl
and SBuf wire layouts and leaves `EventDataProcess()` byte-identical. It does
not fix kevent recipient accounting, tokens, PM failure policy or broad
adapter/service removal lifetime. See `docs/hdf-event-queue-port.md`.

`host-queue-harness.c` is an explicit host test fixture, not a replacement HDF
implementation or product source. `tests/test_hdf_event_queue.py` applies the
patch to temporary source and injects the actual candidate functions into that
fixture. No kernel execution follows from these tests.
