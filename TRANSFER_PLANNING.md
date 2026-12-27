# Automated transfer planning design

`PhotoRename.py --plan-transfer` is a read-only preflight tool. It does not invoke the
production transfer batch, copy media, rename a file, remove a source, tag faces, write a database,
or send email. It inspects only the explicitly supplied source folder and annual destination folders
selected from supported capture-date evidence.

## Planner contract

```powershell
py -3 PhotoRename.py --plan-transfer C:\Synthetic\Autosync ^
  --transfer-archive-root C:\Synthetic\Pictures ^
  --transfer-archive-id synthetic-archive ^
  --transfer-plan-output C:\Synthetic\Plans\transfer-plan.json
```

For JPEG/PNG images, EXIF DateTimeOriginal/DateTime is preferred when valid. Strict compact camera
filenames are the fallback. Filesystem creation time is recorded as an observation only, never as a
capture date. The planner preserves original evidence and asks for review when no supported date is
available. It computes SHA-256 for selected source images and direct files in the relevant annual
destination folder; unavailable annual inventory blocks a proposal rather than assuming an empty
archive.

Core allocates a deterministic monthly sequence from current compliant inventory plus in-memory
batch reservations. Existing compliant canonical names are preserved, never resequenced. Exact
SHA-256 content duplicates, filename collisions, uncertain dates, unsupported media, and exhausted
buckets remain review items. The emitted operation record is `propose_name` / `planned`; it never
claims physical publication.

## Proposed production integration — not enabled

The existing `Copy daily pictures and videos.bat` must remain unchanged until separate approval.
The future controlled workflow would be:

1. Generate and review a transfer plan before copying. Block unapproved, uncertain, duplicate, or
   collision records; retain video handling in the existing workflow until separately designed.
2. For an approved image, copy to the reviewed final filename, verify destination existence, byte
   size, and SHA-256 against the source, then record the verified transfer hash.
3. Delete a source only after that individual final-name copy verification succeeds, preserving the
   batch's current source-cleanup safeguards.
4. Run face recognition only after verified publication. If face tagging changes metadata or bytes,
   calculate and retain a separate post-processing SHA-256; never overwrite the verified transfer
   hash or imply they are identical.
5. Keep existing failure reporting and email summaries, adding separate plan/review, transfer-hash,
   post-processing-hash, and retained-source statuses.

No IDrive configuration, source cleanup behavior, email credential handling, or face-recognition
implementation changes are proposed by this phase.

## Phase 4.4C hardening and synthetic executor

Planning now mirrors the existing transfer's recursive discovery and excludes `Quick Share` paths.
It treats an absent annual folder as a known new destination (not an unavailable archive), scans
nested entries where present for hashes and filename collisions, reserves every accepted canonical
or allocated name in the batch, and flags incoming SHA-256 duplicates. ExifTool DateTimeOriginal is
preferred; CreateDate and ModifyDate are retained as separate evidence and conflicts are reported.

`--execute-transfer-plan` is a separate controlled executor. It is hard-restricted to a directory
containing `.photoarchive_synthetic_test_root`, takes an archive lock, revalidates source bytes and
destination availability, uses a same-directory temporary copy plus non-overwriting hard-link
publication, verifies final bytes, and deletes only the individually verified source. It produces
started/succeeded/failed Core events; execution-level `deferred` is represented by Core `blocked`.
Videos, notifications, and face recognition remain deferred to their existing future workflow.

## Phase 4.4D pilot preparation

The executable candidate `Copy daily pictures and videos - PhotoArchiveCore.bat` accepts only a
`/pilot` configuration. It requires an archive UUID, explicitly contained source/archive roots
under a marked disposable root, and external plan and operation-log locations. The runner creates
a fresh UUID transaction ID for each invocation.
It retains sources, logs `started` and terminal events during execution with the same transaction
ID, and fails closed if the operation log cannot be opened. There is intentionally no production
authorization or production source-deletion path. See
[PROPOSED_DAILY_TRANSFER_REPLACEMENT.md](PROPOSED_DAILY_TRANSFER_REPLACEMENT.md) for setup,
deferred-record policy, preserved video/email responsibilities, and rollback.
