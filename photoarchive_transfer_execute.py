"""Synthetic-root-only transfer execution with fresh revalidation and append-only events."""
from __future__ import annotations
import json
import os
import shutil
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from photoarchive_shadow import _core

MARKER=".photoarchive_synthetic_test_root"

def _inside(path:Path,root:Path)->bool:
    try:path.resolve().relative_to(root.resolve());return True
    except ValueError:return False

@contextmanager
def _lock(root:Path):
    lock=root/".photoarchive_transfer.lock"; handle=None
    try:
        handle=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.write(handle,str(os.getpid()).encode());yield
    finally:
        if handle is not None:os.close(handle);lock.unlink(missing_ok=True)

def _event(operation_log,record,outcome,reason=None):
    source=operation_log.FileEvidence(record.get("source_path"),None,record.get("transfer_hash_sha256"),record.get("transfer_size_bytes"),"source unavailable" if not record.get("source_path") else None)
    destination=operation_log.FileEvidence(record.get("destination_path"),None,record.get("transfer_hash_sha256") if outcome=="succeeded" else None,record.get("transfer_size_bytes") if outcome=="succeeded" else None,"not published" if outcome!="succeeded" else None)
    core_outcome="blocked" if outcome=="deferred" else outcome
    event=operation_log.OperationEvent(str(uuid.uuid4()),str(uuid.uuid4()),datetime.now(timezone.utc),"PhotoRename/transfer-execute",operation_log.OperationType.COPY,operation_log.Outcome(core_outcome),source=source,destination=destination,evidence={"verified_transfer_hash_sha256":record.get("transfer_hash_sha256"),"postprocessing_hash_sha256":None,"face_recognition":"not_run_by_executor","notification":"not_run_by_executor","reason":reason})
    event.validate();return {"schema_version":event.schema_version,"event_id":event.event_id,"transaction_id":event.transaction_id,"recorded_at_utc":event.recorded_at_utc.isoformat(),"operation_type":"copy","outcome":event.outcome.value,"execution_outcome":outcome,"source":{"path":source.observed_path,"sha256":source.sha256,"size":source.size},"destination":{"path":destination.observed_path,"sha256":destination.sha256,"size":destination.size},"evidence":dict(event.evidence)}

def recover_interrupted(archive_root:str,synthetic_root:str)->list[str]:
    root,guard=Path(archive_root),Path(synthetic_root)
    if not (guard/MARKER).is_file() or not _inside(root,guard):raise ValueError("execution is restricted to marked synthetic test roots")
    removed=[]
    for temp in root.rglob(".photoarchive-transfer-*.tmp"):
        temp.unlink();removed.append(str(temp))
    return removed

def execute_transfer_plan(plan:list[dict[str,Any]],archive_root:str,synthetic_root:str)->list[dict[str,Any]]:
    """Copy only validated records; each source is retained unless final verification succeeds."""
    core,error=_core(); root,guard=Path(archive_root),Path(synthetic_root)
    if error: return [{"outcome":"deferred","reason":error}]
    if not (guard/MARKER).is_file() or not _inside(root,guard) or any(not _inside(Path(r.get("source_path",".")),guard) for r in plan):raise ValueError("execution is restricted to marked synthetic test roots")
    _,operation_log,_=core; import photoarchive_core.hashes as hashes; events=[]
    try:
        with _lock(root):
            for record in plan:
                if not record.get("proposed_filename") or record.get("duplicate_content") or record.get("source_filename","").lower().endswith(".mp4"):
                    events.append(_event(operation_log,record,"deferred","record requires review or existing video workflow"));continue
                source,destination=Path(record["source_path"]),Path(record["destination_path"]);events.append(_event(operation_log,record,"started"))
                try:
                    digest,size=hashes.sha256_file(source)
                    if digest!=record["transfer_hash_sha256"] or size!=record["transfer_size_bytes"]:raise RuntimeError("source changed after planning")
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    if destination.exists():raise FileExistsError("destination collision during fresh revalidation")
                    temporary=destination.with_name(f".photoarchive-transfer-{uuid.uuid4().hex}.tmp")
                    with source.open("rb") as incoming,temporary.open("xb") as outgoing:
                        shutil.copyfileobj(incoming,outgoing);outgoing.flush();os.fsync(outgoing.fileno())
                    final_digest,final_size=hashes.sha256_file(temporary)
                    if final_digest!=digest or final_size!=size:raise RuntimeError("temporary copy verification failed")
                    os.link(temporary,destination);temporary.unlink()
                    final_digest,final_size=hashes.sha256_file(destination)
                    if final_digest!=digest or final_size!=size:raise RuntimeError("final publication verification failed")
                    source.unlink();events.append(_event(operation_log,record,"succeeded"))
                except Exception as exc:
                    events.append(_event(operation_log,record,"failed",str(exc)))
    except FileExistsError: return [{"outcome":"deferred","reason":"archive allocation lock is held"}]
    return events

def write_execution_events(path:str,events:list[dict[str,Any]])->None:
    with Path(path).open("a",encoding="utf-8") as stream:
        for event in events:stream.write(json.dumps(event,sort_keys=True)+"\n")
