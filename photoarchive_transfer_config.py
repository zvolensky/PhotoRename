"""Explicit configuration and pilot-only orchestration for the replacement batch."""
from __future__ import annotations
import json
import uuid
from pathlib import Path
from photoarchive_transfer_execute import execute_transfer_plan
from photoarchive_transfer_plan import plan_transfer, write_transfer_plan

REQUIRED={"archive_uuid","source_root","archive_root","plan_location","operations_log","synthetic_test_root","authorization"}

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
def run_pilot_config(path):
    config=load_config(path)
    transaction_id=str(uuid.uuid4())
    configured_plan=Path(config["plan_location"])
    plan_path=configured_plan.with_name(f"{configured_plan.stem}.{transaction_id}{configured_plan.suffix}")
    plan=plan_transfer(config["source_root"],config["archive_root"],config["archive_uuid"],transaction_id);write_transfer_plan(plan_path,plan)
    # Unambiguous proposed records are passed automatically; executor still defers any exception on fresh revalidation.
    events=execute_transfer_plan(plan,config["archive_root"],config["synthetic_test_root"],config["operations_log"],retain_sources=True,transaction_id=transaction_id)
    return transaction_id,str(plan_path),plan,events
