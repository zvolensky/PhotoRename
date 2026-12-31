"""Read-only, recursive transfer planning; it never copies, renames, or removes media."""
from __future__ import annotations
import datetime as dt
import json
import shutil
import struct
import subprocess
import uuid
import os
import re
import os
from pathlib import Path
from typing import Any
from photoarchive_shadow import _core

IMAGE_EXTENSIONS={".jpg",".jpeg",".png"}; VIDEO_EXTENSIONS={".mp4"}

def _tool_dates(path: Path) -> dict[str, str]:
    tool=shutil.which("exiftool") or r"C:\Users\Thomas Zvolensky\AppData\Local\Programs\ExifTool\ExifTool.exe"
    if not Path(tool).is_file(): return {}
    try:
        run=subprocess.run([tool,"-j","-DateTimeOriginal","-CreateDate","-ModifyDate",str(path)],capture_output=True,text=True,check=False,timeout=15)
        data=json.loads(run.stdout); return {key:value for key,value in (data[0] if data else {}).items() if isinstance(value,str)}
    except (OSError, ValueError, subprocess.TimeoutExpired): return {}

def _tiff_original(data: bytes) -> str | None:
    try:
        order="<" if data[:2]==b"II" else ">" if data[:2]==b"MM" else None
        if not order or struct.unpack_from(order+"H",data,2)[0]!=42:return None
        def entries(offset):
            for index in range(struct.unpack_from(order+"H",data,offset)[0]):
                at=offset+2+index*12; yield (*struct.unpack_from(order+"HHII",data,at),at)
        root=list(entries(struct.unpack_from(order+"I",data,4)[0])); offset=next((value for tag,_,_,value,_ in root if tag==0x8769),None)
        for tag,kind,length,value,at in root+(list(entries(offset)) if offset is not None else []):
            if tag==0x9003 and kind==2 and length>=19:
                start=value if length>4 else at+8; raw=data[start:start+length].split(b"\0",1)[0].decode("ascii"); dt.datetime.strptime(raw,"%Y:%m:%d %H:%M:%S"); return raw
    except (IndexError,UnicodeDecodeError,ValueError,struct.error): pass
    return None

def batch_tool_dates(paths: list[Path]) -> dict[str, dict[str, str]]:
    """Use ExifTool once per bounded batch; equivalent fields to _tool_dates."""
    tool=shutil.which("exiftool") or r"C:\Users\Thomas Zvolensky\AppData\Local\Programs\ExifTool\ExifTool.exe"
    if not Path(tool).is_file() or not paths:return {}
    output={}
    for start in range(0,len(paths),100):
        try:
            run=subprocess.run([tool,"-j","-DateTimeOriginal","-CreateDate","-ModifyDate",*[str(path) for path in paths[start:start+100]]],capture_output=True,text=True,check=False,timeout=30)
            for item in json.loads(run.stdout or "[]"):
                source=item.get("SourceFile")
                if source:output[str(Path(source).resolve())]={key:value for key,value in item.items() if key in {"DateTimeOriginal","CreateDate","ModifyDate"} and isinstance(value,str)}
        except (OSError,ValueError,subprocess.TimeoutExpired):
            continue
    return output

def _windows_creation_datetime(path: Path):
    if os.name != "nt": return None
    try:
        stat=path.stat(); raw=getattr(stat,"st_birthtime",None)
        if raw is None: return None
        value=dt.datetime.fromtimestamp(raw).astimezone(); now=dt.datetime.now().astimezone()
        if value > now + dt.timedelta(minutes=5) or value.year < 2000 or value.year > now.year + 1: return None
        return value
    except (OSError,OverflowError,ValueError): return None

def extract_capture_evidence(path: Path, filenames: Any, tool_dates: dict[str,str] | None=None, allow_creation_fallback: bool=False) -> dict[str,Any]:
    """Prefer DateTimeOriginal; report Create/Modify differences rather than silently choosing one."""
    dates=tool_dates if tool_dates is not None else (_tool_dates(path) if path.suffix.casefold() in IMAGE_EXTENSIONS else {})
    original=dates.get("DateTimeOriginal")
    if not original:
        try:
            raw=path.read_bytes(); marker=raw.find(b"Exif\x00\x00"); original=_tiff_original(raw[marker+6:]) if marker>=0 else None
        except OSError: original=None
    observed_creation=_windows_creation_datetime(path)
    evidence={"capture_metadata":None,"recognized_filename":None,"metadata_create_date":dates.get("CreateDate"),"metadata_modify_date":dates.get("ModifyDate"),"filesystem_creation_timestamp":observed_creation.isoformat() if observed_creation else None,"filesystem_creation_time_is_capture_evidence":False,"conflicts":[]}
    if original:
        try:
            value=dt.datetime.strptime(original,"%Y:%m:%d %H:%M:%S"); evidence["capture_metadata"]={"raw":original,"source":"DateTimeOriginal","year":value.year,"month":value.month,"day":value.day}
            for key in ("CreateDate","ModifyDate"):
                if dates.get(key) and dates[key]!=original:evidence["conflicts"].append(f"{key} differs from DateTimeOriginal")
            return evidence
        except ValueError: evidence["conflicts"].append("invalid DateTimeOriginal")
    parsed=filenames.FilenameParser().parse(path.name)
    if parsed.historical_year is not None and parsed.historical_month is not None:evidence["recognized_filename"]={"original_filename":parsed.original_filename,"provenance":parsed.provenance.value,"year":parsed.historical_year,"month":parsed.historical_month,"day":parsed.historical_day,"capture_time":parsed.capture_time.isoformat() if parsed.capture_time else None}
    return evidence

def apply_creation_date_fallback(path: Path, evidence: dict[str,Any]) -> dict[str,Any]:
    if evidence.get("capture_metadata") or evidence.get("recognized_filename") or evidence.get("conflicts"): return evidence
    parsed=__import__("photoarchive_core.filenames",fromlist=["FilenameParser"]).FilenameParser().parse(path.name)
    if parsed.is_finalized_name or parsed.historical_year is not None or parsed.historical_month is not None: return evidence
    if re.search(r"(?:IMG|VID)_\d{8}(?:[_-]\d{6})?",path.stem,re.IGNORECASE) or re.search(r"\b\d{8}\b",path.stem):
        evidence.setdefault("conflicts",[]).append("malformed recognized filename date"); return evidence
    value=_windows_creation_datetime(path)
    if value is not None:
        evidence["creation_date_fallback"]={"local_timestamp":value.isoformat(),"source":"Windows birth/creation timestamp","estimated":True,"capture_date_claim":False,"year":value.year,"month":value.month,"day":value.day}
    return evidence

def _historical(evidence, provenance):
    if value:=evidence["capture_metadata"]:return provenance.HistoricalDate(value["year"],value["month"],value["day"],provenance.DateProvenance.EMBEDDED_CAPTURE_METADATA,provenance.DateCertainty.EXACT)
    if value:=evidence["recognized_filename"]:
        return provenance.HistoricalDate(value["year"],value["month"],value["day"],provenance.DateProvenance(value["provenance"]),provenance.DateCertainty.EXACT if value["day"] else provenance.DateCertainty.PARTIAL)
    if value:=evidence.get("creation_date_fallback"):
        return provenance.HistoricalDate(value["year"],value["month"],value["day"],provenance.DateProvenance.EXTERNAL_RECORD,provenance.DateCertainty.PARTIAL,evidence_reference=value["local_timestamp"])
    return None

def _year_inventory(root,year,archive_id,sequence,hashes):
    folder=root/f"{year:04d}"
    if not folder.exists(): return [],{},"new_destination_folder",folder
    if not folder.is_dir(): return None,{},"destination inventory unavailable: annual path is not a folder",folder
    parser=__import__("photoarchive_core.filenames",fromlist=["FilenameParser"]).FilenameParser(); inventory=[]; digest_paths={}
    try:
        for item in sorted((p for p in folder.rglob("*") if p.is_file()),key=lambda p:str(p.relative_to(folder)).casefold()):
            parsed=parser.parse(item.name)
            # Use names for the destination flat publication namespace; nested entries remain collision candidates.
            if parsed.historical_year==year: inventory.append(sequence.SequenceInventoryItem(sequence.SequenceBucket(archive_id,year,parsed.display_month),item.name,parsed.is_finalized_name))
            digest,_=hashes.sha256_file(item); digest_paths.setdefault(digest,[]).append(str(item.relative_to(folder)))
    except OSError as exc:return None,{},f"destination inventory unavailable: {exc}",folder
    return inventory,digest_paths,"available",folder

def _archive_duplicate_matches(root: Path, digest: str, size: int, limit: int|None = None) -> tuple[list[str],bool,str|None]:
    """Bounded read-only fallback for unknown-date exact-duplicate evidence."""
    matches=[]; scanned=0
    errors=[]
    def onerror(error): errors.append(str(error))
    try:
        candidates=[]
        for folder,_,names in os.walk(root,onerror=onerror):
            for name in names: candidates.append(Path(folder)/name)
        for item in sorted(candidates,key=lambda path:str(path).casefold()):
            scanned += 1
            if limit is not None and scanned > limit: return [],False,"archive duplicate scan limit exceeded"
            try:
                if item.stat().st_size != size: continue
                candidate,_ = __import__("photoarchive_core.hashes", fromlist=["sha256_file"]).sha256_file(item)
                if candidate == digest: matches.append(str(item.relative_to(root)))
            except OSError as exc: errors.append(str(exc))
    except OSError as exc:
        return [],False,f"archive duplicate scan failed: {exc}"
    if errors: return matches,False,"archive duplicate scan incomplete: " + "; ".join(errors[:3])
    return matches,True,None

def _full_event(operation_log,record,transaction_id,outcome="planned",reason=None):
    source=operation_log.FileEvidence(record.get("source_path"),None,record.get("transfer_hash_sha256"),record.get("transfer_size_bytes"),None if record.get("source_path") else "source unavailable")
    destination=operation_log.FileEvidence(record.get("destination_path") or record.get("proposed_filename"),None,record.get("transfer_hash_sha256") if outcome=="succeeded" else None,record.get("transfer_size_bytes") if outcome=="succeeded" else None,"not published" if outcome!="succeeded" else None)
    correlation_id=record["correlation_id"]
    capture_evidence=record.get("capture_evidence") or {}
    event=operation_log.OperationEvent(str(uuid.uuid4()),transaction_id,dt.datetime.now(dt.timezone.utc),"PhotoRename/transfer-plan",operation_log.OperationType.PROPOSE_NAME,operation_log.Outcome(outcome),source=source,destination=destination,evidence={"plan_only":True,"physical_transfer_occurred":False,"postprocessing_hash_sha256":None,"correlation_id":correlation_id,"capture_evidence":capture_evidence,"estimated_date":bool(capture_evidence.get("creation_date_fallback")),"reason":reason})
    event.validate(); return {"schema_version":event.schema_version,"event_id":event.event_id,"transaction_id":event.transaction_id,"correlation_id":correlation_id,"recorded_at_utc":event.recorded_at_utc.isoformat(),"application":event.application,"operation_type":event.operation_type.value,"outcome":event.outcome.value,"source":{"path":source.observed_path,"sha256":source.sha256,"size":source.size},"destination":{"path":destination.observed_path,"sha256":destination.sha256,"size":destination.size,"unavailable_reason":destination.unavailable_reason},"evidence":dict(event.evidence)}

def _normalized_pixels(path: Path):
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as image:
            if getattr(image,"n_frames",1)!=1 or image.mode not in {"L","RGB","RGBA"}: return None
            normalized=ImageOps.exif_transpose(image)
            if normalized.mode not in {"L","RGB","RGBA"}: return None
            return normalized.mode, normalized.size, normalized.tobytes()
    except (OSError,ValueError,ImportError,TypeError): return None

def _historical_pixel_proof(source: Path, history: dict[str,Any], hashes: Any) -> bool:
    if history.get("prior_operation_type")!="copy" or history.get("prior_outcome")!="succeeded" or not history.get("prior_event_id") or not history.get("prior_transaction_id") or not history.get("prior_correlation_id"): return False
    if not isinstance(history.get("backup_path"),str) or not history.get("backup_path") or not isinstance(history.get("destination_path"),str) or not history.get("destination_path"): return False
    backup=Path(history["backup_path"]); destination=Path(history["destination_path"])
    if not backup.is_file() or not destination.is_file(): return False
    try:
        source_hash,source_size=hashes.sha256_file(source); backup_hash,backup_size=hashes.sha256_file(backup)
        if (source_hash,source_size)!=(history.get("source_hash_sha256"),history.get("source_size_bytes")) or (backup_hash,backup_size)!=(source_hash,source_size): return False
        destination_hash,destination_size=hashes.sha256_file(destination)
        post_hash=history.get("post_tag_hash_sha256")
        if post_hash and destination_hash != post_hash: return False
        source_pixels=_normalized_pixels(source); backup_pixels=_normalized_pixels(backup); destination_pixels=_normalized_pixels(destination)
        if source_pixels is None or backup_pixels is None or destination_pixels is None: return False
        return source_pixels==backup_pixels==destination_pixels
    except OSError: return False

def plan_transfer(source_folder:str,archive_root:str,archive_id:str,transaction_id:str|None=None,trusted_transfer_hashes:dict[str,Any]|None=None,allow_creation_fallback:bool=False,allow_historical_pixel_matches:bool=False,prior_rename_candidates:dict[str,list[str]]|None=None,duplicate_scan_limit:int|None=None)->list[dict[str,Any]]:
    core,error=_core(); source,root=Path(source_folder),Path(archive_root)
    transaction_id=transaction_id or str(uuid.uuid4())
    try:uuid.UUID(transaction_id)
    except (ValueError,TypeError,AttributeError):raise ValueError("transaction_id must be a UUID")
    if error:return [{"validation_results":[error,"transfer_planning_blocked"]}]
    if not source.is_dir() or not root.is_dir() or not archive_id:return [{"validation_results":["source folder, archive root, and archive_id are required","transfer_planning_blocked"]}]
    filenames,operation_log,sequence=core; import photoarchive_core.hashes as hashes; import photoarchive_core.provenance as provenance
    state={}; reservations=[]; results=[]; candidates=[]
    files=sorted((p for p in source.rglob("*") if p.is_file()),key=lambda p:str(p.relative_to(source)).casefold())
    for path in files:
        relative=str(path.relative_to(source)); record={"transaction_id":transaction_id,"correlation_id":str(uuid.uuid4()),"source_filename":path.name,"source_relative_path":relative,"source_path":str(path),"destination_year":None,"destination_folder":None,"destination_path":None,"proposed_filename":None,"duplicate_content":None,"collision_warnings":[],"capture_evidence":None,"transfer_hash_sha256":None,"transfer_size_bytes":None,"postprocessing_hash_sha256":None,"postprocessing_hash_status":"unavailable_until_future_face_tagging","validation_results":["plan_only_no_copy_no_source_cleanup_no_rename"]}
        if any(part.casefold()=="quick share" for part in path.relative_to(source).parts):record["validation_results"].append("quick_share_excluded");results.append(record);continue
        if path.suffix.casefold() in VIDEO_EXTENSIONS:record["validation_results"].append("video_handling_remains_existing_transfer_workflow");results.append(record);continue
        if path.suffix.casefold() not in IMAGE_EXTENSIONS:record["validation_results"].append("unsupported_media_for_image_planning");results.append(record);continue
        digest,size=hashes.sha256_file(path);record["transfer_hash_sha256"]=digest;record["transfer_size_bytes"]=size; evidence=extract_capture_evidence(path,filenames);record["capture_evidence"]=evidence; historical=_historical(evidence,provenance)
        if historical is None:
            if prior_rename_candidates and path.name.casefold() in {key.casefold() for key in prior_rename_candidates}:
                candidate_key=next(key for key in prior_rename_candidates if key.casefold()==path.name.casefold()); record["prior_rename_candidates"]=sorted(prior_rename_candidates[candidate_key],key=str.casefold); record["validation_results"].append("prior_standalone_rename_candidate_requires_review"); results.append(record); continue
            if trusted_transfer_hashes and digest in trusted_transfer_hashes:
                histories=trusted_transfer_hashes[digest] if isinstance(trusted_transfer_hashes[digest],list) else [trusted_transfer_hashes[digest]]
                proof=allow_historical_pixel_matches and len(histories)==1 and any(_historical_pixel_proof(path,history,hashes) for history in histories if isinstance(history,dict))
                matches=sorted([history.get("destination_path","") if isinstance(history,dict) else str(history) for history in histories],key=str.casefold)
                kind="sha256_exact_pre_tag_history_pixel_verified" if proof else "sha256_exact_pre_tag_history"
                record["duplicate_content"]={"destination_path":matches[0],"matches":matches,"kind":kind,"historical_pixel_verified":proof,"historical_history":histories[0] if proof and len(histories)==1 else None,"description":"current exact orientation-normalized pixels verified against independently backed-up original" if proof else "historical verified transfer hash; current bytes require integrity review"};record["destination_path"]=matches[0];record["validation_results"].append("duplicate_content_requires_review");results.append(record);continue
            matches,complete,scan_reason=_archive_duplicate_matches(root,digest,size,duplicate_scan_limit)
            if not complete:
                record["validation_results"].append("archive_duplicate_scan_incomplete_requires_review"); record["duplicate_scan_evidence"]={"complete":False,"reason":scan_reason}; results.append(record); continue
            if matches:
                record["duplicate_content"]={"destination_path":str(root/matches[0]),"matches":matches,"kind":"sha256_exact","description":"identical file bytes (SHA-256)"}; record["destination_path"]=str(root/matches[0]); record["validation_results"].append("duplicate_content_requires_review"); results.append(record); continue
            if allow_creation_fallback:
                evidence=apply_creation_date_fallback(path,evidence); record["capture_evidence"]=evidence; historical=_historical(evidence,provenance)
                if historical is not None: record["validation_results"].append("estimated_creation_date_requires_review")
        if historical is None:
            record["validation_results"].append("uncertain_date_requires_review");results.append(record);continue
        candidates.append((historical, relative.casefold(), record))

    # Sequence reservations are intentionally allocated by supported capture time, not source path.
    # Path order remains the deterministic tie-breaker when evidence has no capture time or ties.
    def capture_time_key(record):
        evidence=record.get("capture_evidence") or {}
        raw=(evidence.get("capture_metadata") or {}).get("raw")
        if raw:
            try:
                value=dt.datetime.strptime(raw,"%Y:%m:%d %H:%M:%S").time();return (value.hour,value.minute,value.second)
            except ValueError:
                pass
        captured=(evidence.get("recognized_filename") or {}).get("capture_time")
        if captured:
            try:
                value=dt.time.fromisoformat(captured);return (value.hour,value.minute,value.second)
            except ValueError:
                pass
        return (0,0,0)
    def chronology_key(item):
        historical, relative, _ = item
        return (historical.year, historical.month, historical.day or 0, *capture_time_key(item[2]), relative)
    ordered_candidates=sorted(candidates, key=chronology_key)
    grouped={}
    for historical, _, record in ordered_candidates: grouped.setdefault(record["transfer_hash_sha256"], []).append(record)
    eligible=[]
    for digest, group in grouped.items():
        if len(group)>1:
            matches=sorted((item["source_relative_path"] for item in group), key=str.casefold)
            for record in group:
                record["duplicate_content"]={"matches":matches,"kind":"sha256_exact_incoming_batch","description":"identical file bytes (SHA-256)"}; record["validation_results"].append("duplicate_content_requires_review"); results.append(record)
        else: eligible.append((next(item[0] for item in ordered_candidates if item[2] is group[0]), group[0]))
    for historical, record in eligible:
        digest=record["transfer_hash_sha256"]; relative=record["source_relative_path"]
        record["destination_year"]=historical.year
        if historical.year not in state:state[historical.year]=_year_inventory(root,historical.year,archive_id,sequence,hashes)
        inventory,known,status,folder=state[historical.year];record["destination_folder"]=str(folder)
        if inventory is None:record["validation_results"].append(status);results.append(record);continue
        if status=="new_destination_folder":record["validation_results"].append("new_annual_destination_folder")
        if digest in known:
            matches=sorted(known[digest],key=str.casefold); record["duplicate_content"]={"destination_path":str(folder/matches[0]),"matches":matches,"kind":"sha256_exact","description":"identical file bytes (SHA-256)"};record["destination_path"]=str(folder/matches[0]);record["validation_results"].append("duplicate_content_requires_review");results.append(record);continue
        if trusted_transfer_hashes and digest in trusted_transfer_hashes:
            histories=trusted_transfer_hashes[digest] if isinstance(trusted_transfer_hashes[digest],list) else [trusted_transfer_hashes[digest]]
            proof=allow_historical_pixel_matches and len(histories)==1 and any(_historical_pixel_proof(Path(record["source_path"]),history,hashes) for history in histories if isinstance(history,dict))
            matches=sorted([history.get("destination_path","") if isinstance(history,dict) else str(history) for history in histories],key=str.casefold)
            kind="sha256_exact_pre_tag_history_pixel_verified" if proof else "sha256_exact_pre_tag_history"
            record["duplicate_content"]={"destination_path":matches[0],"matches":matches,"kind":kind,"historical_pixel_verified":proof,"historical_history":histories[0] if proof and len(histories)==1 else None,"description":"current exact orientation-normalized pixels verified against independently backed-up original" if proof else "historical verified transfer hash; current bytes require integrity review"};record["destination_path"]=matches[0];record["validation_results"].append("duplicate_content_requires_review");results.append(record);continue
        path=Path(record["source_path"]); parsed=filenames.FilenameParser().parse(path.name); bucket=sequence.SequenceBucket(archive_id,historical.year,historical.month)
        try:
            if parsed.is_finalized_name and parsed.historical_year==historical.year and parsed.display_month==historical.month:
                proposal_name=path.name; seq=parsed.display_sequence; record["validation_results"].append("compliant_existing_filename_preserved")
                if any(item.relative_path.casefold()==proposal_name.casefold() for item in inventory):raise sequence.CollisionError("compliant filename collides in destination inventory")
            else:
                proposal=sequence.propose_canonical_sequence(bucket,inventory,reservations,historical,path.suffix,parsed.filename_description);proposal_name=proposal.proposed_filename;seq=proposal.sequence
            record["proposed_filename"]=proposal_name;record["destination_path"]=str(folder/proposal_name);record["sequence_allocation_evidence"]={"archive_id":archive_id,"year":bucket.year,"month":bucket.month,"sequence":seq,"inventory_scope":str(folder),"inventory_status":status}
            reservations.append(sequence.SequenceReservation(bucket,seq,proposal_name)); record["operation_event"]=_full_event(operation_log,record,transaction_id)
        except (ValueError,sequence.CollisionError,sequence.SequenceExhaustedError) as exc:record["collision_warnings"].append(str(exc));record["validation_results"].append("proposal_blocked_requires_review")
        results.append(record)
    for record in results:
        if record.get("transfer_hash_sha256") and "operation_event" not in record:
            record["operation_event"]=_full_event(operation_log,record,transaction_id)
    return results

def write_transfer_plan(path:str,plan:list[dict[str,Any]])->None:
    target=Path(path);target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(plan,indent=2,sort_keys=True),encoding="utf-8")
