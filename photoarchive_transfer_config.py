"""Explicit configuration and pilot-only orchestration for the replacement batch."""
from __future__ import annotations
import json
import uuid
from pathlib import Path
from photoarchive_transfer_execute import execute_transfer_plan
from photoarchive_transfer_plan import plan_transfer, write_transfer_plan
from photoarchive_daily_transfer import ProductionExecutionDisabled, run_daily_transfer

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
    if mode not in {"pilot","production"}:raise ValueError("authorization mode must be pilot or production")
    if not isinstance(value.get("tagging"),dict) or not isinstance(value.get("notification"),dict):raise ValueError("tagging and notification configurations are required")
    if not isinstance(value.get("archive_uuid"),str) or not value["archive_uuid"].strip():raise ValueError("archive_uuid must be an approved persistent archive identity")
    if mode=="production":
        if value["authorization"].get("execution_enabled") is not False:raise ValueError("production configuration must explicitly set execution_enabled to false")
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
    if config["authorization"]["mode"]=="production":
        raise ProductionExecutionDisabled("production execution is disabled pending separate authorization")
    return run_daily_transfer(config)
