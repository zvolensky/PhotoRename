# PhotoRename

PhotoRename uses PhotoArchiveCore v0.1.2 for standalone photo-name previews and the separate daily media-transfer workflow. It never treats filesystem creation time as capture evidence.

## Standalone photo naming

Launch PhotoRename normally and select one or more pictures from one annual folder using the native Windows file picker. Only those files are previewed; other archive pictures are neither proposed nor content-hashed. The GUI automatically resolves the validated local archive context from `Documents\MediaTransferConfig\photoarchive-production-supervised.json`; it does not ask for a second configuration file. It shows readable proposals and deferred reasons, then requests confirmation only when guarded in-place archive renames are available. Positional use remains preview-only unless both physical-change flags are supplied; `--archive-config` remains an optional CLI override.

Large previews immediately show a count/phase progress window with Cancel. Supported EXIF fields are read through bounded batch ExifTool calls rather than launching one process per image; hashing and inventory safety checks remain unchanged.

```powershell
C:\Python314\python.exe PhotoRename.py "D:\staging" --archive-config "C:\external\archive.json" --dry-run
```

Names use supported `DateTimeOriginal` evidence first, then recognized camera names such as `IMG_YYYYMMDD_HHMMSS`. Unknown or conflicting dates, duplicates, collisions, unavailable inventory, non-images, and videos are retained unchanged for review. Canonical archive names are preserved. There is no gap reuse, resequencing, overwrite, or retrospective bulk rename.

Physical in-place rename is intentionally narrower: the selected folder must be exactly the configured annual archive folder and the user must explicitly supply both flags. The action is re-planned under the same archive lock used by the daily transfer, rehashed, published without overwrite, and logged to the external Core-compatible operation log.

The GUI uses the same isolated-annual-folder rule automatically and rejects a stale preview after revalidation. The lock is shared with the daily transfer implementation; other applications do not yet participate in a common locking contract.

```powershell
C:\Python314\python.exe PhotoRename.py "C:\Archive\2026" --archive-config "C:\external\archive.json" --isolated-archive-scope --confirm
```

Staging folders are deferred to the transfer workflow because a durable cross-application reservation is not available there. `--dry-run` never writes a log or changes a file.

## Daily media transfer

The nightly transfer is independent of standalone naming. It uses the centrally installed launcher in `C:\Users\Thomas Zvolensky\Documents\Batch files`; do not create additional production BAT files in the repository or alter the original batch. See [DAILY_TRANSFER_DEPLOYMENT.md](DAILY_TRANSFER_DEPLOYMENT.md) and [TRANSFER_PLANNING.md](TRANSFER_PLANNING.md).

Shadow comparison and synthetic transfer CLI interfaces remain available and are read-only or explicitly guarded as documented by their flags.

### Manual capture-date review

For a selected row deferred only because capture-date evidence is missing, use **Set capture date** in the preview. Enter `YYYY-MM` when the day is unknown or `YYYY-MM-DD` for an exact date. The year must match the selected annual folder and calendar dates (including leap days) are validated. The entry stays in memory until the preview is re-planned and explicitly applied, then is recorded as `manual_assignment` provenance in the append-only operation event. Conflicting EXIF evidence, duplicates, collisions and canonical names remain deferred or preserved.

## Validation

After Apply, the results window reports each file as Renamed, Preserved, Deferred, Failed, or Stale preview. Successful rows show verified completion and the results window provides only Close; date-entry and Apply controls are available only in the planning preview.

Exact duplicates are identified by SHA-256 byte equality, never visual similarity. Every matching archive or incoming-batch relative path is retained in the evidence and shown in the horizontally scrollable Exact matches column; duplicate rows remain deferred and cannot be overridden.

Run the complete disposable regression suite:

```powershell
C:\Python314\python.exe -m unittest discover -v
```
