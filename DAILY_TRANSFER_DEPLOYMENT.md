# Daily media transfer replacement — prepared, not deployed

`Copy daily pictures and videos - PhotoArchiveCore.bat` is the replacement candidate. It is not
installed, scheduled, or connected to the original `Copy daily pictures and videos.bat`.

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
preserves original-name video handling, assigns Core monthly sequences for photos, locks image
allocation, verifies size/SHA-256, and emits append-only proposal, copy, tagging-integrity, and
notification records. The verified transfer hash remains separate from the post-tag hash.

`simulate_verified_source_deletion` may be enabled only in a marked disposable pilot root with
`allow_source_deletion: true`; it is how source cleanup is tested without touching production files.

## Production configuration

`transfer_production_config.example.json` documents the intended roots, established tagging
interpreter, and SMTP credential-file location without exposing values. Its
`execution_enabled: false` is the safe default. With it set, the Python runner rejects production
execution before inspecting sources, credentials, or destinations. A separately approved supervised
run must set it to `true`, provide a non-empty approval reference, a non-overlapping durable backup
root, `allow_source_deletion: true`, and an explicit allow-list of one to three source-relative
paths. Every source is copied to the backup root and hash/size-verified before it can be removed.
The original batch remains untouched and the scheduled task must not be switched without separate
approval.

## Deployment and rollback

After separate final approval, retain the original batch unchanged and update the scheduled task
only to invoke this replacement with an approved production configuration. Rollback is simply
restoring the existing task command to the original batch; retain external plans and append-only
operation logs. This phase makes neither change.
