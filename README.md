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
