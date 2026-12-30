"""Controlled copy executor. Production deletion requires separate authorization; synthetic is default."""
from __future__ import annotations
import json, os, shutil, uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from photoarchive_shadow import _core
from photoarchive_transfer_plan import _historical_pixel_proof
MARKER=".photoarchive_synthetic_test_root"

def _inside(path,root):
    try:Path(path).resolve().relative_to(Path(root).resolve());return True
    except ValueError:return False

def _has_reparse_ancestor(path):
    current=Path(path).resolve()
    for candidate in (current,*current.parents):
        try:
            if candidate.exists() and candidate.is_symlink():return True
            if candidate.exists() and bool(candidate.stat().st_file_attributes & 0x400):return True
        except OSError:return True
    return False

def _verified_backup(source,backup_root,transaction_id,correlation_id,hashes):
    root=Path(backup_root)
    if _has_reparse_ancestor(root):raise RuntimeError("backup root contains a reparse point")
    target=root/transaction_id/correlation_id/Path(source).name
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():raise FileExistsError("backup destination already exists")
    with Path(source).open("rb") as incoming,target.open("xb") as outgoing:
        shutil.copyfileobj(incoming,outgoing);outgoing.flush();os.fsync(outgoing.fileno())
    digest,size=hashes.sha256_file(target)
    return target,digest,size
@contextmanager
def _lock(root):
    path=Path(root)/".photoarchive_transfer.lock";fd=None
    try:fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.write(fd,str(os.getpid()).encode());yield
    finally:
        if fd is not None:os.close(fd);path.unlink(missing_ok=True)
def _event(ops,record,tx,outcome,reason=None,pilot=False):
    correlation_id=record.get("correlation_id") or str(uuid.uuid5(uuid.UUID(tx),record.get("source_path", "unavailable")))
    proposal_event_id=record.get("operation_event",{}).get("event_id")
    source=ops.FileEvidence(record.get("source_path"),None,record.get("transfer_hash_sha256"),record.get("transfer_size_bytes"),"source unavailable" if not record.get("source_path") else None)
    dest=ops.FileEvidence(record.get("destination_path"),None,record.get("transfer_hash_sha256") if outcome=="succeeded" else None,record.get("transfer_size_bytes") if outcome=="succeeded" else None,"not published" if outcome!="succeeded" else None)
    core="blocked" if outcome=="deferred" else outcome
    event=ops.OperationEvent(str(uuid.uuid4()),tx,datetime.now(timezone.utc),"PhotoRename/transfer-execute",ops.OperationType.COPY,ops.Outcome(core),source=source,destination=dest,evidence={"verified_transfer_hash_sha256":record.get("transfer_hash_sha256"),"postprocessing_hash_sha256":None,"verified_backup":record.get("backup_evidence"),"duplicate_cleanup":record.get("duplicate_cleanup"),"correlation_id":correlation_id,"proposal_event_id":proposal_event_id,"media_kind":record.get("media_kind","image"),"pilot":pilot,"face_recognition":"preserved_external_responsibility","notification":"preserved_external_responsibility","reason":reason})
    event.validate();return {"schema_version":event.schema_version,"event_id":event.event_id,"transaction_id":tx,"correlation_id":correlation_id,"proposal_event_id":proposal_event_id,"recorded_at_utc":event.recorded_at_utc.isoformat(),"application":event.application,"operation_type":"copy","outcome":event.outcome.value,"execution_outcome":("pilot_succeeded" if pilot and outcome=="succeeded" else outcome),"source":{"path":source.observed_path,"sha256":source.sha256,"size":source.size},"destination":{"path":dest.observed_path,"sha256":dest.sha256,"size":dest.size,"unavailable_reason":dest.unavailable_reason},"evidence":dict(event.evidence)}
def _append(path,event):
    if path:
        target=Path(path);target.parent.mkdir(parents=True,exist_ok=True)
        with target.open("a",encoding="utf-8") as out:
            out.write(json.dumps(event,sort_keys=True)+"\n");out.flush();os.fsync(out.fileno())

def _prepare_log(path):
    """Fail closed before publication when the required external audit sink is unavailable."""
    if not path:
        return
    target=Path(path)
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open("a",encoding="utf-8"):
        pass
def recover_interrupted(archive_root,synthetic_root,transaction_id=None):
    root,guard=Path(archive_root),Path(synthetic_root)
    if not (guard/MARKER).is_file() or not _inside(root,guard):raise ValueError("recovery is restricted to marked synthetic test roots")
    pattern=f".photoarchive-transfer-{transaction_id}-*.tmp" if transaction_id else ".photoarchive-transfer-*.tmp";removed=[]
    for temp in root.rglob(pattern):temp.unlink();removed.append(str(temp))
    return removed
def execute_transfer_plan(plan,archive_root,synthetic_root,events_path=None,retain_sources=False,transaction_id=None,destination_roots=None,allow_videos=False,execution_mode="pilot",backup_root=None,source_roots=None,allow_duplicate_source_cleanup=False,allow_historical_duplicate_cleanup=False):
    core,error=_core();root,guard=Path(archive_root),Path(synthetic_root);tx=transaction_id or str(uuid.uuid4())
    if error:return [{"transaction_id":tx,"execution_outcome":"deferred","reason":error}]
    try:uuid.UUID(tx)
    except (ValueError,TypeError,AttributeError):raise ValueError("transaction_id must be a UUID")
    destinations=[Path(value) for value in (destination_roots or [root])]
    sources=[Path(value) for value in (source_roots or [guard])]
    if execution_mode=="pilot":
        if not (guard/MARKER).is_file() or not _inside(root,guard) or any(not _inside(r.get("source_path","."),guard) or (r.get("destination_path") is not None and not any(_inside(r["destination_path"],allowed) for allowed in destinations)) for r in plan):raise ValueError("execution is restricted to marked synthetic roots and configured containment")
    elif execution_mode=="production":
        if retain_sources is False and not backup_root:raise ValueError("production source cleanup requires a verified backup root")
        critical=[root,*destinations,Path(backup_root)] if backup_root else [root,*destinations]
        if any(_has_reparse_ancestor(item) for item in critical):raise ValueError("production roots may not contain reparse points")
        if any(not any(_inside(r.get("source_path","."),allowed) for allowed in sources) or (r.get("destination_path") is not None and not any(_inside(r["destination_path"],allowed) for allowed in destinations)) for r in plan):raise ValueError("production source or destination escapes configured containment")
    else:raise ValueError("unknown execution mode")
    try:
        _prepare_log(events_path)
    except OSError as exc:
        return [{"transaction_id":tx,"execution_outcome":"deferred","reason":f"operations log unavailable: {exc}"}]
    _,ops,_=core;import photoarchive_core.hashes as hashes;events=[]
    def add(record,outcome,reason=None):
        event=_event(ops,record,tx,outcome,reason,retain_sources);events.append(event);_append(events_path,event)
    try:
        with _lock(root):
            for record in plan:
                is_video=record.get("media_kind")=="video"
                duplicate=record.get("duplicate_content")
                if duplicate and allow_duplicate_source_cleanup:
                    historical=duplicate.get("kind")=="sha256_exact_pre_tag_history_pixel_verified"
                    if execution_mode not in {"pilot","production"} or retain_sources or (duplicate.get("kind")!="sha256_exact" and not (historical and allow_historical_duplicate_cleanup and duplicate.get("historical_pixel_verified") is True)) or not backup_root or not record.get("destination_path") or "quick_share_excluded" in record.get("validation_results",[]):
                        add(record,"deferred","duplicate cleanup requires explicit authorized mode, current-byte match, and verified backup");continue
                    source,destination=Path(record["source_path"]),Path(record["destination_path"]);add(record,"started","duplicate cleanup verification started")
                    try:
                        if not any(_inside(source,allowed) for allowed in sources) or not any(_inside(destination,allowed) for allowed in destinations): raise RuntimeError("duplicate cleanup path escapes configured containment")
                        digest,size=hashes.sha256_file(source)
                        if (digest,size)!=(record.get("transfer_hash_sha256"),record.get("transfer_size_bytes")): raise RuntimeError("duplicate source changed after planning")
                        if not destination.is_file(): raise RuntimeError("current destination is unavailable")
                        if historical:
                            history=duplicate.get("historical_history")
                            if not isinstance(history,dict) or Path(history.get("destination_path","")).resolve()!=destination.resolve() or not _inside(destination, destinations[0]) or not _inside(history.get("backup_path",""), backup_root) or not _historical_pixel_proof(source,history,hashes): raise RuntimeError("historical pixel/backup proof is no longer valid")
                            record["historical_destination_hash_sha256"],record["historical_destination_size_bytes"]=hashes.sha256_file(destination)
                        elif hashes.sha256_file(destination)!=(digest,size): raise RuntimeError("current destination does not match duplicate source bytes")
                        backup,backup_digest,backup_size=_verified_backup(source,backup_root,tx,record.get("correlation_id",uuid.uuid4().hex),hashes)
                        if (backup_digest,backup_size)!=(digest,size): raise RuntimeError("verified duplicate backup mismatch")
                        record["backup_evidence"]={"path":str(backup),"sha256":backup_digest,"size":backup_size};record["duplicate_cleanup"]={"destination_path":str(destination),"verified_sha256":digest,"backup_path":str(backup),"kind":"historical_pixel_verified" if historical else "current_byte_exact"}
                        if hashes.sha256_file(backup)!=(digest,size): raise RuntimeError("new verified backup changed before pre-delete evidence")
                        add(record,"started","verified backup recorded before source cleanup")
                        if hashes.sha256_file(source)!=(digest,size): raise RuntimeError("duplicate source changed after backup")
                        if historical:
                            if Path(history.get("destination_path","")).resolve()!=destination.resolve() or not _historical_pixel_proof(source,history,hashes): raise RuntimeError("historical pixel proof changed before source removal")
                            current_destination_hash,current_destination_size=hashes.sha256_file(destination)
                            record["duplicate_cleanup"]["current_destination_hash_sha256"]=current_destination_hash;record["duplicate_cleanup"]["current_destination_size_bytes"]=current_destination_size
                        elif hashes.sha256_file(destination)!=(digest,size): raise RuntimeError("matched destination changed before source removal")
                        if hashes.sha256_file(backup)!=(digest,size): raise RuntimeError("new backup changed before source removal")
                        source.unlink();add(record,"succeeded","duplicate source removed after destination and backup verification")
                    except Exception as exc:add(record,"failed",str(exc))
                    continue
                if not record.get("execution_approved",True) or not record.get("proposed_filename") or duplicate or (is_video and not allow_videos):
                    add(record,"deferred","record requires review or existing video workflow");continue
                source,destination=Path(record["source_path"]),Path(record["destination_path"]);add(record,"started")
                temporary=None
                try:
                    digest,size=hashes.sha256_file(source)
                    if (digest,size)!=(record["transfer_hash_sha256"],record["transfer_size_bytes"]):raise RuntimeError("source changed after planning")
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    if destination.exists():raise FileExistsError("destination collision during fresh revalidation")
                    temporary=destination.with_name(f".photoarchive-transfer-{tx}-{uuid.uuid4().hex}.tmp")
                    with source.open("rb") as incoming,temporary.open("xb") as outgoing:shutil.copyfileobj(incoming,outgoing);outgoing.flush();os.fsync(outgoing.fileno())
                    if hashes.sha256_file(temporary)!=(digest,size):raise RuntimeError("temporary copy verification failed")
                    os.link(temporary,destination);temporary.unlink();temporary=None
                    if hashes.sha256_file(destination)!=(digest,size):raise RuntimeError("final publication verification failed")
                    # A second check closes the window between copy verification and source removal.
                    if not retain_sources:
                        if hashes.sha256_file(source)!=(digest,size):raise RuntimeError("source changed before removal")
                        if execution_mode=="production":
                            backup,backup_digest,backup_size=_verified_backup(source,backup_root,tx,record.get("correlation_id",uuid.uuid4().hex),hashes)
                            if (backup_digest,backup_size)!=(digest,size):raise RuntimeError("verified backup mismatch")
                            record["backup_evidence"]={"path":str(backup),"sha256":backup_digest,"size":backup_size}
                            # Preserve durable, append-only backup evidence before cleanup.
                            add(record,"started","verified backup recorded before source cleanup")
                            if hashes.sha256_file(source)!=(digest,size):raise RuntimeError("source changed after backup before removal")
                    if not retain_sources:source.unlink()
                    add(record,"succeeded")
                except Exception as exc:
                    add(record,"failed",str(exc))
    except FileExistsError:return [{"transaction_id":tx,"outcome":"blocked","execution_outcome":"deferred","reason":"archive allocation lock is held"}]
    return events
def write_execution_events(path,events):
    for event in events:_append(path,event)
