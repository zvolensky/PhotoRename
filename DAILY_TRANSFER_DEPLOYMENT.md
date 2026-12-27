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
`execution_enabled: false` setting is mandatory. The executable batch rejects `/production`, and
the Python runner rejects production configurations before inspecting sources, credentials, or
destinations.

## Deployment and rollback

After separate final approval, retain the original batch unchanged and update the scheduled task
only to invoke this replacement with an approved production configuration. Rollback is simply
restoring the existing task command to the original batch; retain external plans and append-only
operation logs. This phase makes neither change.
