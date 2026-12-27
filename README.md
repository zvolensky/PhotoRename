# PhotoRename

PhotoRename is a small Python utility that renames files in a folder based on each file's creation timestamp. It is designed for quick photo/file cleanup by converting filenames into a standard `YYYYMMDD_HHMMSS.ext` format.

## Features

- Renames files using the file system creation timestamp
- Keeps the original file extension
- Skips files already using the desired naming pattern
- Resolves name collisions by appending suffixes like `_1`, `_2`, etc.
- Supports a dry-run mode for previewing changes
- Includes a helper batch file for Windows users

## Files

- `PhotoRename.py` - main script
- `run_photorename.bat` - Windows batch helper to invoke the script
- `test_console.py` - sample console-style test script
- `test_rename.py` - basic functional test for the rename logic

## Requirements

- Python 3.7+ (or whichever version is available in the local `.venv`)
- Windows is recommended for the bundled `.bat` helper, although the script itself is cross-platform

## Usage

### Interactive mode

Run the script without arguments to open a folder picker dialog:

```powershell
python PhotoRename.py
```

### Folder mode

Process a specific folder directly:

```powershell
python PhotoRename.py "C:\path\to\folder"
```

### Dry-run mode

Preview the rename operations without modifying files:

```powershell
python PhotoRename.py "C:\path\to\folder" --dry-run
```

### Console mode

If you want the console window to remain open after execution, use:

```powershell
python PhotoRename.py "C:\path\to\folder" --console
```

## Windows helper

Double-click `run_photorename.bat` to run the script using the local `.venv` Python if present, or the system Python otherwise. If no folder path is supplied, the script will prompt for a folder and pause at the end so you can review output.

Example:

```powershell
run_photorename.bat "C:\path\to\folder" --dry-run
```

## Testing

Formal unit tests are available in `test_photorename.py`.

```powershell
python -m unittest test_photorename.py
```

The existing `test_rename.py` and `test_console.py` files are demonstration scripts and are not currently part of the formal unit test suite.

## Notes

- The script uses `os.path.getctime()` for file timestamps. On some platforms, this may represent metadata change time rather than the original creation date.
- This tool does not currently extract EXIF metadata from photos.

## PhotoArchiveCore shadow mode

PhotoArchiveCore integration is opt-in and read-only. Install the approved local wheel with the
pinned dependency in `requirements-photoarchive-shadow.txt`, then run:

```powershell
py -3 PhotoRename.py "C:\synthetic-test-folder" --shadow-core --shadow-archive-inventory "C:\test-context\archive.json" --shadow-events-dir "C:\test-events"
```

Shadow mode does not call the rename path. It prints JSON comparison rows for the original name,
existing PhotoRename proposal, Core proposal, filename-date provenance, filesystem creation-time
observation, sequence evidence, collision warnings, and validation results. It does not read EXIF,
so capture metadata is explicitly reported as unread; filesystem creation time is never treated as
capture-date evidence.

The required context is an explicitly supplied JSON file; missing context blocks Core allocation
rather than assuming an empty archive. It contains `archive_id`, `inventory`, and optional
`reservations`, for example:

```json
{
  "archive_id": "synthetic-archive",
  "inventory": [{"year": 1995, "month": 4, "relative_path": "1995-04-003-UNK.jpg"}],
  "reservations": [{"year": 1995, "month": 4, "sequence": 4, "relative_path": "1995-04-004-UNK.jpg"}]
}
```

`--shadow-events-dir` is optional but must be outside the selected folder. It appends
Core-compatible proposal events with `outcome: planned`, `shadow_only: true`, and
`physical_rename_occurred: false`; those records never assert a completed rename. If the library
is absent or not exactly v0.1.2, shadow mode reports that validation result and leaves normal
PhotoRename behavior unaffected.

## Transfer planning

See [TRANSFER_PLANNING.md](TRANSFER_PLANNING.md) for the read-only
`--plan-transfer` preflight interface and the controlled executor. The original
`Copy daily pictures and videos.bat` remains unchanged. The separately supplied
`Copy daily pictures and videos - PhotoArchiveCore.bat` is an executable *pilot-only* wrapper:
it accepts only `/pilot` plus an explicit marked-synthetic configuration, retains all sources,
and is not installed or scheduled by this phase.

See [DAILY_TRANSFER_DEPLOYMENT.md](DAILY_TRANSFER_DEPLOYMENT.md) for the complete replacement
candidate, pilot configuration, fail-closed production configuration, and rollback procedure.
