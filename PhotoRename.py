"""PhotoRename CLI: guarded Core-based standalone naming plus existing transfer interfaces."""
from __future__ import annotations
import argparse, json, logging, sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from photoarchive_shadow import format_comparisons, shadow_compare
from photoarchive_standalone import execute_standalone, plan_standalone, parse_manual_date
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

def _result_state(record):
    action=record.get("action")
    validations=" ".join(record.get("validation_results",[])).lower()
    if action=="renamed": return "Renamed", "Completed successfully; destination verified"
    if "preview_changed_requires_new_confirmation" in validations: return "Stale preview", "Preview changed during revalidation; no rename performed"
    if "rename_failed:" in validations: return "Failed", next((value for value in record.get("validation_results",[]) if value.startswith("rename_failed:")), "Rename failed; source retained")
    if record.get("duplicate_evidence"): return "Exact duplicate", "identical file bytes (SHA-256); see matching paths"
    if action=="preserve": return "Preserved", "Canonical filename preserved"
    if action=="defer": return "Deferred", "; ".join(record.get("collision_warnings") or record.get("validation_results",[])[-2:])
    return "Review", "; ".join(record.get("collision_warnings") or record.get("validation_results",[])[-2:])

def _show_preview(root, records, allow_apply, manual_dates=None, results_mode=False):
    if results_mode:
        renamed=sum(_result_state(record)[0]=="Renamed" for record in records)
        preserved=sum(_result_state(record)[0]=="Preserved" for record in records)
        deferred=sum(_result_state(record)[0] in {"Deferred","Exact duplicate"} for record in records)
        failed=sum(_result_state(record)[0] in {"Failed","Stale preview"} for record in records)
        heading=f"Renamed: {renamed}    Preserved: {preserved}    Deferred: {deferred}    Failed/stale: {failed}"
        title="PhotoRename results"
    else:
        proposed=sum(record.get("action")=="rename" for record in records); preserved=sum(record.get("action")=="preserve" for record in records); deferred=len(records)-proposed-preserved
        heading=f"Proposed renames: {proposed}    Preserved canonical names: {preserved}    Deferred: {deferred}"
        title="PhotoRename preview"
    window=tk.Toplevel(root);window.title(title);width=min(1100,max(800,root.winfo_screenwidth()-100));height=min(700,max(450,root.winfo_screenheight()-180));window.geometry(f"{width}x{height}");window.minsize(700,400)
    ttk.Label(window,text=heading).pack(anchor="w",padx=12,pady=8)
    frame=ttk.Frame(window);frame.pack(fill="both",expand=True,padx=12);tree=ttk.Treeview(frame,columns=("status","original","proposed","matches","reason"),show="headings");
    for column,title,size in (("status","Status",140),("original","Original",260),("proposed","Proposed",260),("matches","Exact matches",420),("reason","Reason",420)):tree.heading(column,text=title);tree.column(column,width=size,stretch=True)
    vertical=ttk.Scrollbar(frame,orient="vertical",command=tree.yview);horizontal=ttk.Scrollbar(frame,orient="horizontal",command=tree.xview);tree.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set);tree.grid(row=0,column=0,sticky="nsew");vertical.grid(row=0,column=1,sticky="ns");horizontal.grid(row=1,column=0,sticky="ew");frame.rowconfigure(0,weight=1);frame.columnconfigure(0,weight=1)
    for record in records:
        matches=record.get("duplicate_evidence",{}).get("matches",[])
        if results_mode: status,reason=_result_state(record)
        else: status="Exact duplicate" if matches else {"rename":"Rename","preserve":"Preserve","defer":"Review"}.get(record.get("action"),"Review");reason=("identical file bytes (SHA-256); review duplicate" if matches else "; ".join(record.get("collision_warnings") or record.get("validation_results",[])[-2:]))
        tree.insert("", "end", values=(status,record.get("source_filename",""),record.get("proposed_filename") or "", " | ".join(matches),reason))
    choice=[False]; updates={}; buttons=ttk.Frame(window);buttons.pack(fill="x",padx=12,pady=10)
    def close(value=False):choice[0]=value;window.destroy()
    def set_date():
        selected_item=tree.selection()
        if not selected_item:
            messagebox.showinfo("Set capture date","Select one deferred date-related row first.",parent=window); return
        item=tree.item(selected_item[0]); source=item["values"][1]
        record=next((r for r in records if r.get("source_filename")==source),None)
        reason=" ".join(record.get("validation_results",[])) if record else ""
        if not record or record.get("action")!="defer" or not any(token in reason.lower() for token in ("date","capture","unknown")):
            messagebox.showinfo("Set capture date","Only deferred rows awaiting date evidence can be resolved.",parent=window); return
        dialog=tk.Toplevel(window); dialog.title("Set capture date"); dialog.transient(window); dialog.resizable(False,False)
        ttk.Label(dialog,text="Enter capture date as YYYY-MM or YYYY-MM-DD.\nThe year must match the selected annual archive folder.").pack(anchor="w",padx=12,pady=(12,6))
        value=tk.StringVar(); entry=ttk.Entry(dialog,textvariable=value,width=18); entry.pack(anchor="w",padx=12); error=ttk.Label(dialog,text="",foreground="red"); error.pack(anchor="w",padx=12,pady=4)
        def accept():
            try:
                folder_year=int(__import__("pathlib").Path(record["source_path"]).parent.name)
                parse_manual_date(value.get().strip(),folder_year)
            except (ValueError,TypeError) as exc:
                error.config(text=str(exc)); return
            updates[record["source_path"]]=value.get().strip(); dialog.destroy(); close(False)
        ttk.Button(dialog,text="Apply date to preview",command=accept).pack(anchor="e",padx=12,pady=(2,12)); entry.focus_set(); dialog.bind("<Return>",lambda _event:accept()); window.wait_window(dialog)
    if not results_mode: ttk.Button(buttons,text="Set capture date",command=set_date).pack(side="left")
    ttk.Button(buttons,text="Close" if results_mode else "Cancel",command=lambda:close(False)).pack(side="right")
    if allow_apply and not results_mode:ttk.Button(buttons,text="Apply reviewed renames",command=lambda:close(True)).pack(side="right",padx=(0,8))
    window.protocol("WM_DELETE_WINDOW",lambda:close(False));window.lift();window.focus_force();root.wait_window(window);return choice[0],updates

def _run_gui(config_path):
    root=tk.Tk();root.title("PhotoRename");root.geometry("420x120");root.withdraw();selected=list(filedialog.askopenfilenames(parent=root,title="Select pictures to preview",initialdir=r"C:\Users\Thomas Zvolensky\Pictures",filetypes=[("Pictures","*.jpg *.jpeg *.png"), ("All files","*.*")]))
    if not selected:return
    folder=str(__import__("pathlib").Path(selected[0]).parent)
    if any(__import__("pathlib").Path(path).parent!=__import__("pathlib").Path(folder) for path in selected):
        messagebox.showerror("PhotoRename","Select files from one annual folder only. No files were changed.");return
    root.deiconify();root.lift();cancelled=[False];manual_dates={};progress=tk.Toplevel(root);progress.title("PhotoRename preview")
    label=tk.Label(progress,text="Preparing preview...");label.pack(padx=16,pady=8)
    tk.Button(progress,text="Cancel",command=lambda:cancelled.__setitem__(0,True)).pack(pady=(0,8))
    def update(done,total,phase):
        label.config(text=f"{phase}: {done} of {total}");progress.update_idletasks();progress.update()
    try:
        records=plan_standalone(folder,config_path,progress=update,cancelled=lambda:cancelled[0],selected_paths=selected,manual_dates=manual_dates)
    except InterruptedError:
        progress.destroy();messagebox.showinfo("PhotoRename preview","Preview cancelled. No files were changed.");return
    finally:
        if progress.winfo_exists():progress.destroy()
    while True:
        proposed={record["source_path"]:record["destination_path"] for record in records if record.get("action")=="rename"}
        apply,updates=_show_preview(root,records,bool(proposed),manual_dates)
        if updates:
            manual_dates.update(updates)
            records=plan_standalone(folder,config_path,selected_paths=selected,manual_dates=manual_dates)
            continue
        if not apply:return
        completed=execute_standalone(folder,config_path,confirm=True,isolated_scope=True,expected=proposed,selected_paths=selected,manual_dates=manual_dates)
        _show_preview(root,completed,False,manual_dates,results_mode=True); return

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
