# Proposed daily media transfer replacement — not installed

This is a deployment design, not an executable production replacement. The current scheduled
`Copy daily pictures and videos.bat` is unchanged. No production path, credential, task, or email
configuration is referenced here.

## Required controlled flow

1. Run `PhotoRename.py --plan-transfer` against the Autosync source and configured archive root.
   The plan recursively discovers files, excludes `Quick Share`, consults ExifTool DateTimeOriginal
   first, preserves conflicting metadata evidence, and hashes only the relevant annual inventory.
2. Persist the plan outside source/archive folders and obtain explicit review approval for every
   record. Unknown dates, duplicates, collision warnings, and videos remain deferred.
3. Invoke `--execute-transfer-plan` only after replacing its synthetic-root guard with an approved
   production authorization mechanism. The executor must acquire the archive allocation lock,
   rehash each source, revalidate the destination, copy to a same-directory temporary file, verify
   size/SHA-256, atomically publish without overwrite, then delete that one source.
4. Record started, succeeded, failed, and deferred events. Keep the pre-tag verified transfer hash
   immutable. Run face recognition after publication; if it changes bytes or metadata, compute a
   separate post-processing hash.
5. Preserve the existing video, face-recognition, failure-email, and log-summary responsibilities.
   Add plan approval, deferred reason, verified-transfer hash, and post-processing-hash fields.

## Deployment gates

- Validate against a representative disposable archive with the actual face-tagging interpreter.
- Review lock recovery, hard-link support, antivirus/locked-file behavior, notification failure,
  and post-tag byte changes.
- Confirm the approved archive UUID, root, plan-retention location, operator approval record, and
  rollback/source-retention policy.
- Replace the batch only after a separate approval; do not modify scheduled execution in Phase 4.4C.
