"""PhotoRename CLI: guarded Core-based standalone naming plus existing transfer interfaces."""
from __future__ import annotations
import argparse, json, logging, sys
import tkinter as tk
from tkinter import filedialog, messagebox
from photoarchive_shadow import format_comparisons, shadow_compare
from photoarchive_standalone import execute_standalone, plan_standalone
from photoarchive_transfer_config import plan_daily_transfer_config, run_daily_transfer_config, run_pilot_config
from photoarchive_transfer_execute import execute_transfer_plan
from photoarchive_transfer_plan import plan_transfer, write_transfer_plan

DEFAULT_ARCHIVE_CONFIG="C:\\Users\\Thomas Zvolensky\\Documents\\MediaTransferConfig\\photoarchive-production-supervised.json"

def rename_files_in_folder(folder_path, archive_config=None, dry_run=True, confirm=False, isolated_scope=False):
    """Core-based non-recursive standalone preview; ctime is never capture evidence."""
    return execute_standalone(folder_path, archive_config, confirm=bool(confirm and not dry_run), isolated_scope=isolated_scope)

def _preview_text(records):
    proposed=[record for record in records if record.get("action")=="rename"]
    preserved=[record for record in records if record.get("action")=="preserve"]
    deferred=[record for record in records if record.get("action")=="defer"]
    lines=[f"Proposed in-place renames: {len(proposed)}",f"Canonical names preserved: {len(preserved)}",f"Skipped/deferred: {len(deferred)}",""]
    lines.extend(f"{record['source_filename']} -> {record['proposed_filename']}" for record in proposed[:100])
    if len(proposed)>100:lines.append(f"... {len(proposed)-100} additional proposals omitted from this dialog")
    if deferred:
        lines.extend(["","Skipped/deferred:"])
        lines.extend(f"{record.get('source_filename','unknown')}: {record.get('validation_results',[])[-1]}" for record in deferred[:100])
        if len(deferred)>100:lines.append(f"... {len(deferred)-100} additional deferred items omitted")
    return "\n".join(lines)

def _run_gui(config_path):
    root=tk.Tk();root.withdraw();folder=filedialog.askdirectory(title="Select Folder to Preview")
    if not folder:return
    cancelled=[False];progress=tk.Toplevel(root);progress.title("PhotoRename preview")
    label=tk.Label(progress,text="Preparing preview...");label.pack(padx=16,pady=8)
    tk.Button(progress,text="Cancel",command=lambda:cancelled.__setitem__(0,True)).pack(pady=(0,8))
    def update(done,total,phase):
        label.config(text=f"{phase}: {done} of {total}");progress.update_idletasks();progress.update()
    try:
        records=plan_standalone(folder,config_path,progress=update,cancelled=lambda:cancelled[0])
    except InterruptedError:
        progress.destroy();messagebox.showinfo("PhotoRename preview","Preview cancelled. No files were changed.");return
    finally:
        if progress.winfo_exists():progress.destroy()
    proposed={record["source_path"]:record["destination_path"] for record in records if record.get("action")=="rename"}
    preview=_preview_text(records)
    if not proposed:
        messagebox.showinfo("PhotoRename preview",preview);return
    messagebox.showinfo("PhotoRename preview",preview+"\n\nOnly the configured annual archive folder is eligible for in-place rename.")
    if not messagebox.askyesno("Confirm archive rename","Apply exactly these in-place archive renames? The archive will be revalidated under its lock."):
        return
    completed=execute_standalone(folder,config_path,confirm=True,isolated_scope=True,expected=proposed)
    messagebox.showinfo("PhotoRename result",_preview_text(completed))

def main():
    parser=argparse.ArgumentParser(description="Preview or safely rename selected archive photos with PhotoArchiveCore.")
    parser.add_argument("folder",nargs="?",help="Selected folder only; no recursive standalone processing.")
    parser.add_argument("--dry-run",action="store_true",help="Preview only; never writes logs or renames.")
    parser.add_argument("--console",action="store_true")
    parser.add_argument("--archive-config",help="Explicit validated archive configuration required for Core naming.")
    parser.add_argument("--confirm",action="store_true",help="Permit physical in-place rename only with --isolated-archive-scope.")
    parser.add_argument("--isolated-archive-scope",action="store_true",help="Selected folder must be the configured annual archive folder.")
    parser.add_argument("--shadow-core",action="store_true");parser.add_argument("--shadow-archive-inventory");parser.add_argument("--shadow-events-dir")
    parser.add_argument("--plan-transfer");parser.add_argument("--transfer-archive-root");parser.add_argument("--transfer-archive-id");parser.add_argument("--transfer-plan-output")
    parser.add_argument("--execute-transfer-plan");parser.add_argument("--execution-archive-root");parser.add_argument("--synthetic-test-root");parser.add_argument("--execution-events-output")
    parser.add_argument("--run-transfer-config");parser.add_argument("--run-daily-transfer-config");parser.add_argument("--plan-daily-transfer-config")
    args=parser.parse_args();logging.basicConfig(level=logging.INFO,format="%(message)s",stream=sys.stdout)
    if args.run_transfer_config:
        tx,path,plan,events=run_pilot_config(args.run_transfer_config);logging.info(json.dumps({"transaction_id":tx,"plan_path":path,"plan":plan,"events":events},sort_keys=True));return
    if args.run_daily_transfer_config:logging.info(json.dumps(run_daily_transfer_config(args.run_daily_transfer_config),sort_keys=True));return
    if args.plan_daily_transfer_config:logging.info(json.dumps(plan_daily_transfer_config(args.plan_daily_transfer_config),sort_keys=True));return
    if args.execute_transfer_plan:
        plan=json.loads(open(args.execute_transfer_plan,encoding="utf-8").read());logging.info(json.dumps(execute_transfer_plan(plan,args.execution_archive_root or "",args.synthetic_test_root or "",args.execution_events_output),sort_keys=True));return
    if args.plan_transfer:
        plan=plan_transfer(args.plan_transfer,args.transfer_archive_root or "",args.transfer_archive_id or "");logging.info(json.dumps(plan,sort_keys=True))
        if args.transfer_plan_output:write_transfer_plan(args.transfer_plan_output,plan)
        return
    folder=args.folder
    if not folder:
        _run_gui(args.archive_config or DEFAULT_ARCHIVE_CONFIG);return
    if folder and args.shadow_core:logging.info(format_comparisons(shadow_compare(folder,args.shadow_archive_inventory,args.shadow_events_dir)));return
    if folder:
        if args.confirm and not args.isolated_archive_scope:parser.error("physical standalone rename requires --confirm and --isolated-archive-scope")
        for record in rename_files_in_folder(folder,args.archive_config,dry_run=args.dry_run,confirm=args.confirm,isolated_scope=args.isolated_archive_scope):logging.info(json.dumps(record,sort_keys=True))
    else:logging.info("No folder selected.")

if __name__=="__main__":main()
