# Daily media transfer replacement — deployed for unattended use

`Copy daily pictures and videos - PhotoArchiveCore.bat` is the replacement launcher. Install a copy
as `C:\Users\Thomas Zvolensky\Documents\Batch files\Copy daily pictures and videos - PhotoArchiveCore.bat`;
the original `Copy daily pictures and videos.bat` remains byte-for-byte unchanged. The replacement
uses the explicitly configured `C:\Python314\python.exe` and PhotoRename application folder, so its
location beside the original batch does not alter Python imports or launcher behavior. Installing it
does not change the scheduled task.

## Pilot configuration

Copy `transfer_config.example.json` to an external location and set only disposable paths beneath a
marked `.photoarchive_synthetic_test_root`. Configure the persistent archive UUID, source root,
image archive root, video root, external plan/log locations, the established `tag_faces1.py`
interpreter and script, and a `simulated` notification output path.

Run:

```powershell
.\Copy daily pictures and videos - PhotoArchiveCore.bat /pilot "D:\disposable-media-pilot\daily-transfer.json"
```

The runner recursively excludes `Quick Share`, uses capture evidence to select image year folders,
preserves original-name video handling, assigns Core monthly sequences for photos in capture date/time
order within a run (with deterministic path ties), locks image
allocation, verifies size/SHA-256, and emits append-only proposal, copy, tagging-integrity, and
notification records. The verified transfer hash remains separate from the post-tag hash.

`simulate_verified_source_deletion` may be enabled only in a marked disposable pilot root with
`allow_source_deletion: true`; it is how source cleanup is tested without touching production files.

`allow_creation_date_fallback` is opt-in. When no DateTimeOriginal or supported filename date exists,
the planner may use only the Windows birth/creation timestamp as an explicitly estimated external record;
it never uses modification time, never calls the estimate capture evidence, and records the original
timestamp and estimated provenance. Invalid, unavailable, future, or implausible timestamps remain deferred.

`allow_historical_pixel_matches` is a separate conservative review policy. It requires a trusted prior
successful transfer record, a physically present independently verified original backup, matching recorded
source hash/size, and exact orientation-normalized RGB pixels for the current destination. Missing post-tag
hashes cause a new integrity observation rather than fabrication. Historical matches remain retained by
default and are not re-tagged or deleted by this release.

## Production configuration

`transfer_production_config.example.json` documents the intended roots, established tagging
interpreter, and SMTP credential-file location without exposing values. Its
`execution_enabled: false` is the safe default. With it set, the Python runner rejects production
execution before inspecting sources, credentials, or destinations. `production` remains the separate
one-to-three-file supervised mode and requires its own explicit allow-list.

`unattended_production` is a distinct authorization mode: it requires `execution_enabled: true`,
`unattended_enabled: true`, a non-empty unattended approval reference, `allow_source_deletion: true`,
a non-overlapping durable backup root, and a configured free-space reserve. It rejects reuse of the
supervised allow-list. On every scheduled run it plans from current inventory, locks allocation,
revalidates each source and destination, transfers only unambiguous records, writes a verified backup
and durable backup-evidence event, rehashes the source after backup, and only then removes that source.
Duplicates, ambiguous dates, collisions, unreadable paths, and Quick Share entries are deferred with
their sources retained. Existing archive filenames are never resequenced or overwritten; late arrivals
append after existing recognized/reserved monthly sequences. Videos retain their original filenames and
use the configured video root. Successful image and video transfers each retain a verified backup, then
rehash the source and delete only that verified original; no deferred, failed, duplicate, or uncertain
source is deleted.

The optional `allow_duplicate_source_cleanup` policy is accepted only under the separately authorized
`production` or marked synthetic `pilot` execution path, with source cleanup enabled, a verified backup
root, and a current destination hash and size equal to the freshly rehashed incoming source. It writes
backup evidence before unlinking, rehashes both source and matched destination immediately before unlink,
and never deletes an archive copy. Historical pre-tag matches, incoming-batch duplicates, uncertain dates,
Quick Share items, and changed or unverified inputs remain retained. The production flag remains disabled
until the external authorization configuration is explicitly updated after review.

## Notification summaries

SMTP summaries are concise plain text, not raw JSON. They report local timing, unique file-level
picture/video and verified-cleanup counts, review/failure reasons, tag status, completed filename
mappings, and external transaction/plan/log references. Detailed hashes and operation records remain
only in the external append-only plan and JSONL log. Subject status is `[OK]` only with no review items,
`[REVIEW REQUIRED]` for deferred items, `[ERRORS]` for failures, and `[NO MEDIA]` when nothing is found.
Each exception includes its source-relative path, all matching archive or incoming-batch paths when
available, whether the match is current-byte or historical pre-tag evidence, backup/integrity status,
and a recommended next action.

Retain all verified backups until a separately approved retention policy exists; the backup root grows
with every cleaned source. The original batch remains byte-for-byte unchanged. Scheduled switchover
requires separate approval and is reversible by restoring the original task action.

## Deployment and rollback

After separate final approval and a successful disposable launch from the installed batch location,
retain the original batch unchanged and update the single existing scheduled task only to invoke this
replacement as `/unattended "C:\external\config.json"`. Rollback is simply restoring the exported
task XML or its original batch action; retain external plans, append-only operation logs, and verified
backups. Do not create a second scheduled task.
