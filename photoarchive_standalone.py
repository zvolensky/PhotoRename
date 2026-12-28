"""Safe, non-recursive Core-based planning and guarded in-place archive renames."""
from __future__ import annotations

import json
import os
import uuid
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from photoarchive_shadow import _core
from photoarchive_transfer_execute import _append, _has_reparse_ancestor, _lock
from photoarchive_transfer_plan import IMAGE_EXTENSIONS, _historical, batch_tool_dates, extract_capture_evidence

def parse_manual_date(value: str, folder_year: int):
    from photoarchive_core import provenance
    match=re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?",value.strip())
    if not match: raise ValueError("enter YYYY-MM or YYYY-MM-DD")
    year,month,day=int(match.group(1)),int(match.group(2)),int(match.group(3) or 0)
    if year!=folder_year: raise ValueError(f"date year must match selected annual folder {folder_year}")
    try:
        import calendar
        if month<1 or month>12 or (day and not 1<=day<=calendar.monthrange(year,month)[1]): raise ValueError("date is not a valid calendar date")
    except (ValueError,IndexError): raise ValueError("date is not a valid calendar date")
    return provenance.HistoricalDate(year,month,day or None,provenance.DateProvenance.MANUAL_ASSIGNMENT,provenance.DateCertainty.EXACT if day else provenance.DateCertainty.PARTIAL,evidence_reference="user-entered standalone date")


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def load_archive_config(path: str | None) -> tuple[dict[str, Any] | None, str | None]:
    if not path:
        return None, "explicit archive configuration is required"
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        root = Path(value["archive_root"])
        log = Path(value["operations_log"])
        if not isinstance(value.get("archive_uuid"), str) or not value["archive_uuid"].strip():
            raise ValueError("archive_uuid is required")
        if not root.is_dir() or _has_reparse_ancestor(root):
            raise ValueError("archive root is unavailable or contains a reparse point")
        if not log.parent.is_dir() or _has_reparse_ancestor(log.parent) or _inside(log, root):
            raise ValueError("external durable operations log is required")
        return value, None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return None, f"archive configuration is invalid: {exc}"


def _time_key(record: dict[str, Any]) -> tuple[int, int, int]:
    evidence = record.get("capture_evidence") or {}
    raw = (evidence.get("capture_metadata") or {}).get("raw")
    if raw:
        try:
            value = datetime.strptime(raw, "%Y:%m:%d %H:%M:%S").time(); return value.hour, value.minute, value.second
        except ValueError:
            pass
    value = (evidence.get("recognized_filename") or {}).get("capture_time")
    try:
        value = datetime.fromisoformat(f"2000-01-01T{value}").time(); return value.hour, value.minute, value.second
    except (TypeError, ValueError):
        return 0, 0, 0


def _inventory(root: Path, year: int, excluded: set[Path], selected_sizes: set[int], archive_id: str, sequence: Any, hashes: Any) -> tuple[list[Any], dict[str, str], set[str]]:
    folder = root / str(year)
    if not folder.is_dir():
        raise ValueError("authoritative annual inventory is unavailable")
    parser = __import__("photoarchive_core.filenames", fromlist=["FilenameParser"]).FilenameParser()
    inventory, digests, names = [], {}, set()
    for item in sorted((p for p in folder.rglob("*") if p.is_file()), key=lambda p: str(p.relative_to(folder)).casefold()):
        names.add(item.name.casefold())
        parsed = parser.parse(item.name)
        if parsed.historical_year == year:
            bucket = sequence.SequenceBucket(archive_id, year, parsed.display_month)
            inventory.append(sequence.SequenceInventoryItem(bucket, item.name, parsed.is_finalized_name))
        if item.resolve() not in excluded and item.stat().st_size in selected_sizes:
            digest, _ = hashes.sha256_file(item); digests.setdefault(digest, []).append(str(item.relative_to(folder)))
    return inventory, digests, names


def plan_standalone(folder_path: str, archive_config_path: str | None, progress=None, cancelled=None, selected_paths: list[str] | None = None, manual_dates: dict[str,str] | None = None) -> list[dict[str, Any]]:
    folder = Path(folder_path).resolve(); config, error = load_archive_config(archive_config_path)
    if not folder.is_dir():
        return [{"source_path": str(folder), "validation_results": ["selected folder is unavailable"]}]
    core, core_error = _core(); results: list[dict[str, Any]] = []
    files = sorted(([Path(path).resolve() for path in selected_paths] if selected_paths is not None else [p for p in folder.iterdir() if p.is_file()]), key=lambda p: p.name.casefold())
    if any(not path.is_file() or path.parent.resolve()!=folder for path in files):
        return [{"source_path":str(path),"validation_results":["selected files must be direct files from one folder"]} for path in files]
    if error or core_error:
        return [{"source_path": str(p), "source_filename": p.name, "validation_results": [error or core_error, "no_physical_rename"]} for p in files]
    filenames, _, sequence = core; from photoarchive_core import hashes, provenance
    if progress: progress(0,len(files),"Reading capture evidence")
    dates=batch_tool_dates([path for path in files if path.suffix.casefold() in IMAGE_EXTENSIONS])
    root = Path(config["archive_root"]).resolve(); excluded = {p.resolve() for p in files}; state: dict[int, tuple[list[Any], dict[str, list[str]], set[str]]] = {}; reservations = []; candidates = []; selected_sizes=set()
    folder_year=int(folder.name) if folder.name.isdigit() and len(folder.name)==4 else None
    for index,path in enumerate(files,1):
        if cancelled and cancelled(): raise InterruptedError("preview cancelled")
        if progress: progress(index,len(files),"Hashing and reading capture evidence")
        record = {"source_path": str(path), "source_filename": path.name, "source_relative_path": path.name, "destination_path": None, "proposed_filename": None, "capture_evidence": None, "transfer_hash_sha256": None, "transfer_size_bytes": None, "validation_results": ["standalone_preview_only"], "collision_warnings": [], "action": "defer"}
        if path.suffix.casefold() not in IMAGE_EXTENSIONS:
            record["validation_results"].append("non_image_or_video_unchanged"); results.append(record); continue
        digest, size = hashes.sha256_file(path); record["transfer_hash_sha256"], record["transfer_size_bytes"] = digest, size; selected_sizes.add(size)
        evidence = extract_capture_evidence(path, filenames, dates.get(str(path.resolve()),{})); record["capture_evidence"] = evidence
        historical = _historical(evidence, provenance)
        parsed = filenames.FilenameParser().parse(path.name)
        # Finalized archive names are immutable here, even if later evidence disagrees.
        if parsed.is_finalized_name:
            record["proposed_filename"] = path.name; record["destination_path"] = str(path); record["action"] = "preserve"; record["validation_results"].append("canonical_filename_preserved")
            if historical is None:
                record["validation_results"].append("canonical_filename_capture_evidence_unavailable")
            elif (parsed.historical_year, parsed.display_month) != (historical.year, historical.month):
                record["validation_results"].append("canonical_filename_conflicts_with_capture_evidence_preserved")
            results.append(record); continue
        manual_value = None
        if manual_dates:
            for key, value in manual_dates.items():
                if Path(key).resolve() == path:
                    manual_value = value
                    break
        if historical is None and manual_value is not None and folder_year is not None:
            try:
                historical=parse_manual_date(manual_value,folder_year)
                record["manual_capture_date"]=manual_value; record["capture_evidence"]["manual_assignment"]={"value":manual_value,"provenance":"manual_assignment"}; record["validation_results"].append("manual_capture_date_applied")
            except ValueError as exc:
                record["validation_results"].append(str(exc))
        if historical is None or evidence.get("conflicts"):
            record["validation_results"].append("unsupported_or_conflicting_capture_date_requires_review"); results.append(record); continue
        candidates.append((historical, _time_key(record), path.name.casefold(), record))
    parser = filenames.FilenameParser()
    ordered_candidates=sorted(candidates, key=lambda item: (item[0].year, item[0].month, item[0].day or 0, *item[1], item[2]))
    candidate_groups: dict[str,list[dict[str,Any]]] = {}
    for _, _, _, record in ordered_candidates:
        candidate_groups.setdefault(record["transfer_hash_sha256"], []).append(record)
    eligible=[]
    for digest, group in candidate_groups.items():
        if len(group) > 1:
            matches=[record["source_relative_path"] for record in group]
            for record in group:
                record["duplicate_evidence"]={"kind":"incoming_batch","sha256":digest,"matches":sorted(matches,key=str.casefold),"description":"identical file bytes (SHA-256)"}
                record["validation_results"].append("exact_duplicate_incoming_batch_requires_review")
                results.append(record)
        else:
            eligible.append(group[0])
    for record in eligible:
        historical=next(item[0] for item in ordered_candidates if item[3] is record)
        source = Path(record["source_path"]); digest = record["transfer_hash_sha256"]
        if source.parent.resolve() != (root / str(historical.year)).resolve():
            record["validation_results"].append("outside_configured_isolated_annual_archive_scope"); results.append(record); continue
        try:
            if historical.year not in state:
                state[historical.year] = _inventory(root, historical.year, excluded, selected_sizes, config["archive_uuid"], sequence, hashes)
            inventory, known, names = state[historical.year]
            if digest in known:
                record["duplicate_evidence"]={"kind":"archive","sha256":digest,"matches":sorted(known[digest],key=str.casefold),"description":"identical file bytes (SHA-256)"}
                record["validation_results"].append("exact_duplicate_in_archive_requires_review"); results.append(record); continue
            parsed = parser.parse(source.name)
            bucket = sequence.SequenceBucket(config["archive_uuid"], historical.year, historical.month)
            proposal = sequence.propose_canonical_sequence(bucket, inventory, reservations, historical, source.suffix, parsed.filename_description)
            if proposal.proposed_filename.casefold() in names:
                raise sequence.CollisionError("case-insensitive destination collision")
            record["proposed_filename"] = proposal.proposed_filename; record["destination_path"] = str(source.with_name(proposal.proposed_filename)); record["action"] = "rename"; record["sequence_allocation_evidence"] = {"archive_uuid": config["archive_uuid"], "year": historical.year, "month": historical.month, "sequence": proposal.sequence}; reservations.append(sequence.SequenceReservation(bucket, proposal.sequence, proposal.proposed_filename)); names.add(proposal.proposed_filename.casefold()); results.append(record)
        except (ValueError, sequence.CollisionError, sequence.SequenceExhaustedError) as exc:
            record["collision_warnings"].append(str(exc)); record["validation_results"].append("allocation_requires_review"); results.append(record)
    return results


def _event(record: dict[str, Any], transaction_id: str, outcome: str, parent: str | None = None, reason: str | None = None) -> dict[str, Any]:
    _, operations, _ = _core()[0]
    source = operations.FileEvidence(record["source_path"], record["source_relative_path"], record.get("transfer_hash_sha256"), record.get("transfer_size_bytes"))
    destination = operations.FileEvidence(record.get("destination_path"), record.get("proposed_filename"), record.get("transfer_hash_sha256") if outcome == "succeeded" else None, record.get("transfer_size_bytes") if outcome == "succeeded" else None, "not renamed" if outcome != "succeeded" else None)
    event = operations.OperationEvent(str(uuid.uuid4()), transaction_id, datetime.now(timezone.utc), "PhotoRename/standalone", operations.OperationType.RENAME, operations.Outcome(outcome), source=source, destination=destination, parent_event_id=parent, evidence={"capture_evidence": record.get("capture_evidence"), "sequence_allocation_evidence": record.get("sequence_allocation_evidence"), "reason": reason, "reversal_reference": record.get("source_path")})
    event.validate(); return {"schema_version": event.schema_version, "event_id": event.event_id, "transaction_id": transaction_id, "correlation_id": record["source_relative_path"], "recorded_at_utc": event.recorded_at_utc.isoformat(), "application": event.application, "operation_type": "rename", "outcome": outcome, "source": {"path": source.observed_path, "sha256": source.sha256, "size": source.size}, "destination": {"path": destination.observed_path, "sha256": destination.sha256, "size": destination.size}, "evidence": dict(event.evidence), "parent_event_id": parent}


def execute_standalone(folder_path: str, archive_config_path: str, confirm: bool = False, isolated_scope: bool = False, expected: dict[str, str] | None = None, selected_paths: list[str] | None = None, manual_dates: dict[str,str] | None = None) -> list[dict[str, Any]]:
    records = plan_standalone(folder_path, archive_config_path, selected_paths=selected_paths, manual_dates=manual_dates)
    if not confirm or not isolated_scope:
        return records
    config, error = load_archive_config(archive_config_path)
    if error: raise ValueError(error)
    root = Path(config["archive_root"])
    try:
        with _lock(root):
            records = plan_standalone(folder_path, archive_config_path, selected_paths=selected_paths, manual_dates=manual_dates); tx = str(uuid.uuid4())
            current = {record["source_path"]: record["destination_path"] for record in records if record.get("action") == "rename"}
            if expected is not None and current != expected:
                for record in records: record.setdefault("validation_results", []).append("preview_changed_requires_new_confirmation")
                return records
            for record in records:
                if record.get("action") != "rename": continue
                planned = _event(record, tx, "planned"); _append(config["operations_log"], planned); started = _event(record, tx, "started", planned["event_id"]); _append(config["operations_log"], started)
                source, destination = Path(record["source_path"]), Path(record["destination_path"])
                try:
                    from photoarchive_core.hashes import sha256_file
                    if sha256_file(source) != (record["transfer_hash_sha256"], record["transfer_size_bytes"]): raise RuntimeError("source changed after preview")
                    if destination.exists(): raise FileExistsError("destination collision during revalidation")
                    os.link(source, destination)
                    if sha256_file(destination) != (record["transfer_hash_sha256"], record["transfer_size_bytes"]): raise RuntimeError("rename publication verification failed")
                    source.unlink(); _append(config["operations_log"], _event(record, tx, "succeeded", started["event_id"])); record["action"] = "renamed"
                except Exception as exc:
                    _append(config["operations_log"], _event(record, tx, "failed", started["event_id"], str(exc))); record["validation_results"].append(f"rename_failed: {exc}")
    except FileExistsError:
        for record in records: record.setdefault("validation_results", []).append("archive_lock_held_requires_review")
    return records
