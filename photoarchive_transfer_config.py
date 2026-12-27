"""Explicit configuration and pilot-only orchestration for the replacement batch."""
from __future__ import annotations
import json
import uuid
from pathlib import Path
from photoarchive_transfer_execute import _has_reparse_ancestor, execute_transfer_plan
from photoarchive_transfer_plan import plan_transfer, write_transfer_plan
from photoarchive_daily_transfer import ProductionExecutionDisabled, prepare_daily_plan, run_daily_transfer

REQUIRED={"archive_uuid","source_root","archive_root","plan_location","operations_log","synthetic_test_root","authorization"}
DAILY_REQUIRED=REQUIRED|{"video_root","tagging","notification"}

def _inside(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False

def load_config(path):
    value=json.loads(Path(path).read_text(encoding="utf-8"))
    missing=REQUIRED-set(value)
    if missing or not isinstance(value.get("authorization"),dict):raise ValueError(f"transfer configuration missing: {sorted(missing)}")
    if value["authorization"].get("mode")!="pilot_only" or value["authorization"].get("allow_source_deletion") is not False:raise ValueError("only explicit pilot_only authorization with source retention is allowed")
    if "transaction_id" in value["authorization"]:raise ValueError("run transaction IDs are generated for each pilot run and must not be configured")
    if not value["archive_uuid"].strip():raise ValueError("archive_uuid must be an approved persistent archive identity")
    guard=Path(value["synthetic_test_root"])
    if not (guard/".photoarchive_synthetic_test_root").is_file():raise ValueError("pilot configuration requires a marked synthetic_test_root")
    if not _inside(value["source_root"],guard) or not _inside(value["archive_root"],guard):raise ValueError("source_root and archive_root must be contained by synthetic_test_root")
    for location in (value["plan_location"],value["operations_log"]):
        if _inside(location,value["source_root"]) or _inside(location,value["archive_root"]):raise ValueError("plan and operations log locations must be external to source and archive roots")
    return value

def load_daily_config(path):
    value=json.loads(Path(path).read_text(encoding="utf-8"))
    missing=DAILY_REQUIRED-set(value)
    if missing or not isinstance(value.get("authorization"),dict):raise ValueError(f"daily transfer configuration missing: {sorted(missing)}")
    mode=value["authorization"].get("mode")
    if mode not in {"pilot","production","unattended_production"}:raise ValueError("authorization mode must be pilot, production, or unattended_production")
    if not isinstance(value.get("tagging"),dict) or not isinstance(value.get("notification"),dict):raise ValueError("tagging and notification configurations are required")
    if not isinstance(value.get("archive_uuid"),str) or not value["archive_uuid"].strip():raise ValueError("archive_uuid must be an approved persistent archive identity")
    if mode in {"production","unattended_production"}:
        enabled=value["authorization"].get("execution_enabled")
        if enabled is not False and enabled is not True:raise ValueError("production configuration must explicitly set execution_enabled")
        if enabled is True:
            required={"backup_root","production_approval_reference"}
            if required-set(value):raise ValueError(f"production execution configuration missing: {sorted(required-set(value))}")
            roots=(value["source_root"],value["archive_root"],value["video_root"],value["backup_root"])
            if any(not Path(root).is_dir() for root in roots):raise ValueError("production source, archive, video, and backup roots must exist")
            if any(_has_reparse_ancestor(root) for root in roots):raise ValueError("production roots may not contain reparse points")
            if any(_inside(first,second) or _inside(second,first) for index,first in enumerate(roots) for second in roots[index+1:]):raise ValueError("production roots must not overlap")
            for location in (value["plan_location"],value["operations_log"]):
                parent=Path(location).parent
                if not parent.is_dir() or _has_reparse_ancestor(parent) or any(_inside(location,root) for root in roots):raise ValueError("production plan and log locations must be durable, external directories")
            if value["authorization"].get("allow_source_deletion") is not True:raise ValueError("production cleanup requires explicit allow_source_deletion true")
            if mode=="production":
                if value["authorization"].get("unattended_enabled") is True:raise ValueError("supervised production cannot enable unattended authorization")
                allowed=value["authorization"].get("allowed_source_relative_paths")
                maximum=value["authorization"].get("supervised_max_files")
                if not isinstance(allowed,list) or not isinstance(maximum,int) or not 1<=maximum<=3 or not 1<=len(allowed)<=maximum:raise ValueError("production execution requires an explicit 1..3 file supervised bound")
            else:
                approval=value["authorization"].get("unattended_approval_reference")
                minimum=value["authorization"].get("minimum_free_bytes")
                if value["authorization"].get("unattended_enabled") is not True or not isinstance(approval,str) or not approval.strip():raise ValueError("unattended production requires an explicit unattended approval reference")
                if not isinstance(minimum,int) or minimum < 1048576:raise ValueError("unattended production requires a minimum_free_bytes reserve of at least 1 MiB")
                if value["authorization"].get("allowed_source_relative_paths") or value["authorization"].get("supervised_max_files") not in (None,0):raise ValueError("unattended production must not reuse a supervised allow-list")
        return value
    guard=Path(value["synthetic_test_root"])
    if not (guard/".photoarchive_synthetic_test_root").is_file():raise ValueError("pilot configuration requires a marked synthetic_test_root")
    for root in (value["source_root"],value["archive_root"],value["video_root"]):
        if not _inside(root,guard):raise ValueError("pilot source, archive, and video roots must be contained by synthetic_test_root")
    for location in (value["plan_location"],value["operations_log"],value["notification"].get("output_path","")):
        if not location or not _inside(location,guard) or any(_inside(location,root) for root in (value["source_root"],value["archive_root"],value["video_root"])):raise ValueError("pilot plans, logs, and notification output must be external and contained by synthetic_test_root")
    if value["notification"].get("mode")!="simulated":raise ValueError("pilot notification mode must be simulated")
    if value["authorization"].get("simulate_verified_source_deletion") and value["authorization"].get("allow_source_deletion") is not True:raise ValueError("simulated source deletion requires explicit allow_source_deletion true")
    return value
def run_pilot_config(path):
    config=load_config(path)
    transaction_id=str(uuid.uuid4())
    configured_plan=Path(config["plan_location"])
    plan_path=configured_plan.with_name(f"{configured_plan.stem}.{transaction_id}{configured_plan.suffix}")
    plan=plan_transfer(config["source_root"],config["archive_root"],config["archive_uuid"],transaction_id);write_transfer_plan(plan_path,plan)
    # Unambiguous proposed records are passed automatically; executor still defers any exception on fresh revalidation.
    events=execute_transfer_plan(plan,config["archive_root"],config["synthetic_test_root"],config["operations_log"],retain_sources=True,transaction_id=transaction_id)
    return transaction_id,str(plan_path),plan,events

def run_daily_transfer_config(path):
    config=load_daily_config(path)
    if config["authorization"]["mode"] in {"production","unattended_production"} and config["authorization"].get("execution_enabled") is not True:
        raise ProductionExecutionDisabled("production execution is disabled pending separate authorization")
    return run_daily_transfer(config)

def plan_daily_transfer_config(path):
    config=load_daily_config(path)
    transaction_id, plan_path, plan=prepare_daily_plan(config)
    return {"transaction_id":transaction_id,"plan_path":str(plan_path),"plan":plan}
