"""
PhotoRename.py
----------------
Small utility to rename files by their creation timestamp.

Behavior:
    - For each file in the target folder, the script constructs a target filename
        using the file's creation time and the pattern YYYYMMDD_HHMMSS.ext.
    - Files already named in the desired pattern are skipped.
    - If a target filename already exists, the script appends suffixes _1, _2, etc.
    - The script logs progress and errors to stdout so a console window (like one
        opened by a helper .bat) can display the activity.

Usage (CLI):
    - Interactive (GUI folder picker):
            python PhotoRename.py
        - Non-interactive (process the given folder):
            python PhotoRename.py "C:/path/to/folder"
        - Dry-run example (shows planned renames, doesn't change files):
            python PhotoRename.py "C:/path/to/folder" --dry-run
        - Console mode (pause at end; useful when running via a .bat that opened a console):
            python PhotoRename.py "C:/path/to/folder" --console

Notes:
    - A companion batch file `run_photorename.bat` is provided. When the batch
        file is double-clicked, it automatically adds `--console` so the console
        window remains visible until a key is pressed.
    - By default the script uses the file's creation timestamp (ctime). For
        photo files you may prefer to extract EXIF capture timestamps. This script
        currently does not extract EXIF data.
    - Logging is set to INFO level and printed to stdout, which is suitable for
        console-based review or piping to log files.
"""

import os
import json
import datetime
import sys
import logging
import argparse
import tkinter as tk
from tkinter import filedialog
from photoarchive_shadow import format_comparisons, shadow_compare
from photoarchive_transfer_plan import plan_transfer, write_transfer_plan
from photoarchive_transfer_execute import execute_transfer_plan, write_execution_events
from photoarchive_transfer_config import plan_daily_transfer_config, run_daily_transfer_config, run_pilot_config

def rename_files_in_folder(folder_path, dry_run=False):
    """Rename files in `folder_path` using creation timestamps.

    Args:
        folder_path (str): Path to folder to process.
        dry_run (bool): If True, only log the actions that would be taken.

    Notes:
        - This function logs messages via `logging.info`/`logging.error` so
          they are visible in the console opened by a batch script.
        - The function uses os.path.getctime (file creation time) for the
          timestamp. If a file already has the desired name format it is
          skipped. Name collisions are resolved by adding a suffix.
    """
    for filename in os.listdir(folder_path):
        file_path = os.path.join(folder_path, filename)
        if os.path.isfile(file_path):
            # Get the creation timestamp of the file.
            try:
                create_time = os.path.getctime(file_path)
            except Exception as e:
                logging.error(f"Error getting creation time for {filename}: {e}")
                continue
            create_datetime = datetime.datetime.fromtimestamp(create_time)
            
            # Format the new filename using creation date.
            new_filename_base = create_datetime.strftime("%Y%m%d_%H%M%S")
            file_extension = os.path.splitext(filename)[1]  # keep the dot (e.g., ".txt")
            new_filename = new_filename_base + file_extension
            new_file_path = os.path.join(folder_path, new_filename)
            
            # If the current filename already equals the desired filename, skip renaming.
            # Use normcase+abspath to avoid false positives due to casing on Windows or different path forms.
            if os.path.normcase(os.path.abspath(file_path)) == os.path.normcase(os.path.abspath(new_file_path)):
                logging.info(f"Skipped: {filename} already matches desired format")
                continue

            # Resolve filename collisions by appending a suffix.
            suffix = 1
            while os.path.exists(new_file_path):
                new_filename = f"{new_filename_base}_{suffix}{file_extension}"
                new_file_path = os.path.join(folder_path, new_filename)
                suffix += 1
            
            try:
                if dry_run:
                    logging.info(f"Would rename: {filename} -> {new_filename}")
                else:
                    os.rename(file_path, new_file_path)
                    logging.info(f"Renamed: {filename} -> {new_filename}")
            except Exception as e:
                logging.error(f"Error renaming {filename}: {e}")

def main():
    parser = argparse.ArgumentParser(description="Rename files in a folder based on creation timestamps.")
    parser.add_argument("folder", nargs="?", help="Folder path to process. If omitted, a folder picker is shown.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be renamed, but don't actually rename files.")
    parser.add_argument("--console", action="store_true", help="Run in console mode and pause at the end (useful when run from a batch file).")
    parser.add_argument("--shadow-core", action="store_true", help="Read-only PhotoArchiveCore comparison; never renames files.")
    parser.add_argument("--shadow-archive-inventory", help="Required JSON inventory/reservation context for Core sequence allocation.")
    parser.add_argument("--shadow-events-dir", help="Optional external directory for shadow proposal-event records.")
    parser.add_argument("--plan-transfer", help="Read-only source folder for automated-transfer planning; never transfers media.")
    parser.add_argument("--transfer-archive-root", help="Existing archive root; only proposed annual folders are inspected.")
    parser.add_argument("--transfer-archive-id", help="Persistent archive UUID/identity required for Core allocation.")
    parser.add_argument("--transfer-plan-output", help="Optional JSON file for a non-mutating transfer plan.")
    parser.add_argument("--execute-transfer-plan", help="Synthetic-test-only JSON plan to execute with verified copy/delete safeguards.")
    parser.add_argument("--execution-archive-root", help="Archive root for synthetic transfer execution.")
    parser.add_argument("--synthetic-test-root", help="Marked synthetic root required for execution.")
    parser.add_argument("--execution-events-output", help="Optional JSONL output for execution events.")
    parser.add_argument("--run-transfer-config", help="Run only an explicit pilot-only transfer configuration.")
    parser.add_argument("--run-daily-transfer-config", help="Run a configured daily-transfer pilot; production configurations are disabled.")
    parser.add_argument("--plan-daily-transfer-config", help="Create a read-only daily-transfer plan from an explicit configuration.")
    args = parser.parse_args()

    # Configure logging to write to stdout so it appears in the console opened by the .bat file.
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logging.root.handlers = []
    logging.root.addHandler(handler)
    logging.root.setLevel(logging.INFO)

    if args.run_transfer_config:
        transaction_id, plan_path, plan, events = run_pilot_config(args.run_transfer_config)
        logging.info(json.dumps({"transaction_id": transaction_id, "plan_path": plan_path, "plan": plan, "events": events}, sort_keys=True))
        return
    if args.run_daily_transfer_config:
        logging.info(json.dumps(run_daily_transfer_config(args.run_daily_transfer_config), sort_keys=True))
        return
    if args.plan_daily_transfer_config:
        logging.info(json.dumps(plan_daily_transfer_config(args.plan_daily_transfer_config), sort_keys=True))
        return
    if args.execute_transfer_plan:
        plan = json.loads(open(args.execute_transfer_plan, encoding="utf-8").read())
        events = execute_transfer_plan(plan, args.execution_archive_root or "", args.synthetic_test_root or "", args.execution_events_output)
        logging.info(json.dumps(events, sort_keys=True))
        return
    if args.plan_transfer:
        plan = plan_transfer(args.plan_transfer, args.transfer_archive_root or "", args.transfer_archive_id or "")
        logging.info(json.dumps(plan, sort_keys=True))
        if args.transfer_plan_output:
            write_transfer_plan(args.transfer_plan_output, plan)
        return

    folder = args.folder
    if not folder:
        # Hide the root Tkinter window.
        root = tk.Tk()
        root.withdraw()
        folder = filedialog.askdirectory(title="Select Folder to Rename Files")

    if folder and args.shadow_core:
        logging.info("PhotoArchiveCore shadow mode: no files, metadata, or application state will be changed.\n")
        logging.info(format_comparisons(shadow_compare(folder, args.shadow_archive_inventory, args.shadow_events_dir)))
    elif folder:
        logging.info(f"Processing files in folder: {folder}\n")
        rename_files_in_folder(folder, dry_run=args.dry_run)
    else:
        logging.info("No folder selected.")

    if args.console:
        # Wait for any key (Windows) or Enter (other platforms) so the console doesn't close.
        try:
            if sys.platform.startswith('win'):
                # Use msvcrt to read a single key (any key) on Windows.
                import msvcrt
                logging.info('\nProcessing finished. Press any key to continue...')
                msvcrt.getch()
            else:
                input('\nProcessing finished. Press Enter to continue...')
        except Exception:
            # If there is no console to read from, ignore and exit.
            pass


if __name__ == "__main__":
    main()
