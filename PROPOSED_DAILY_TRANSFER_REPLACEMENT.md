# Controlled daily media transfer replacement — pilot prepared, not installed

`Copy daily pictures and videos - PhotoArchiveCore.bat` is an executable replacement candidate.
It is deliberately limited to `/pilot` and an explicitly supplied JSON configuration. It has not
replaced `Copy daily pictures and videos.bat`, has not been scheduled, and cannot enable production
source deletion.

## Pilot setup

1. Make a disposable copy of the source and archive trees beneath one disposable root. Create the
   empty marker file `.photoarchive_synthetic_test_root` at that root.
2. Copy `transfer_config.example.json` outside both disposable source and archive roots. Set the
   approved persistent archive UUID, the contained source/archive roots, external plan and JSONL
   operation-log paths. Authorization must be exactly `pilot_only` with
   `allow_source_deletion: false`; the runner generates a fresh UUID transaction ID for every run.
3. Run:

   ```powershell
   .\Copy daily pictures and videos - PhotoArchiveCore.bat /pilot "D:\disposable-media-pilot\pilot-config.json"
   ```

The runner first writes the non-mutating plan to a transaction-specific JSON file beside the
configured external plan location. It then
automatically processes only unambiguous image records: supported capture date, complete and
available annual inventory, no duplicate content, no collision, and a validated Core proposal.
Unknown dates, exact duplicates, collisions, unavailable inventory, videos, unsupported files, and
fresh revalidation failures are deferred with their source retained.

Each accepted record emits a `started` event before copy work and a terminal `succeeded`, `failed`,
or `deferred` event to the configured append-only external log. Both events use the configured
transaction UUID. The executor checks root containment, holds the archive allocation lock, uses a
same-directory temporary file and non-overwriting publication, validates source and destination
size/SHA-256, and rehashes the source immediately before any possible removal. In pilot mode no
source is removed. Interrupted temporary files can be recovered by transaction ID only.

## Existing responsibilities retained

The current video handling, face-recognition processing, transfer-summary email, and their
credentials/configuration remain with the original batch workflow. This candidate does not call
them. The operation record preserves the verified pre-tag transfer hash and reserves a distinct
post-processing hash field. A disposable-fixture regression test exercised the installed
`tag_faces1.py` writer and confirmed that tagging changes the file hash.

## Production activation is intentionally unavailable

There is no production authorization mode in this release. A future, separately approved change
would need a production configuration with an approved archive UUID, explicit root allow-list,
durable external plan/log retention, an operator authorization record, a source-deletion policy,
and integration tests for the existing video, tagging, email, and notification flow. Until then,
the only executable mode retains sources and rejects roots outside the marked disposable fixture.

## Rollback

No rollback action is currently needed: the original batch and scheduled task are untouched. If a
future approved pilot installation is reverted, point the scheduled task or shortcut back to the
unchanged original `Copy daily pictures and videos.bat`, remove the replacement invocation, and
retain the external plan and append-only operation log for audit. Never delete a source as part of
rollback; review any `started` records lacking a terminal event and use transaction-specific
recovery only for disposable pilot temporary files.
