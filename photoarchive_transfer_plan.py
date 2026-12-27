"""Non-mutating transfer planning; no copy, rename, deletion, tag, or email APIs."""
from __future__ import annotations

import datetime as dt
import json
import struct
import uuid
from pathlib import Path
from typing import Any

from photoarchive_shadow import _core

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
VIDEO_EXTENSIONS = {".mp4"}


def _exif_datetime(data: bytes) -> str | None:
    """Read DateTimeOriginal (or DateTime) from TIFF bytes without writing metadata."""
    try:
        endian = data[:2]; order = "<" if endian == b"II" else ">" if endian == b"MM" else None
        if order is None or struct.unpack_from(order + "H", data, 2)[0] != 42: return None
        def entries(offset: int):
            count = struct.unpack_from(order + "H", data, offset)[0]
            for index in range(count):
                at = offset + 2 + index * 12
                tag, kind, length, value = struct.unpack_from(order + "HHII", data, at)
                yield tag, kind, length, value, at
        first = struct.unpack_from(order + "I", data, 4)[0]
        roots = list(entries(first)); exif = next((value for tag, _, _, value, _ in roots if tag == 0x8769), None)
        candidates = roots + (list(entries(exif)) if exif is not None else [])
        for tag, kind, length, value, at in candidates:
            if tag in {0x9003, 0x0132} and kind == 2 and length >= 19:
                start = value if length > 4 else at + 8
                raw = data[start:start + length].split(b"\0", 1)[0].decode("ascii")
                dt.datetime.strptime(raw, "%Y:%m:%d %H:%M:%S")
                return raw
    except (IndexError, UnicodeDecodeError, ValueError, struct.error):
        return None
    return None


def extract_capture_evidence(path: Path, filenames: Any) -> dict[str, Any]:
    """Metadata has priority; recognized camera names are fallback evidence, never ctime."""
    evidence = {"capture_metadata": None, "recognized_filename": None,
                "filesystem_creation_timestamp": dt.datetime.fromtimestamp(path.stat().st_ctime).isoformat(),
                "filesystem_creation_time_is_capture_evidence": False}
    raw: str | None = None
    try:
        if path.suffix.casefold() in IMAGE_EXTENSIONS:
            data = path.read_bytes()
            if data.startswith(b"\xff\xd8"):
                marker = data.find(b"Exif\x00\x00")
                raw = _exif_datetime(data[marker + 6:]) if marker >= 0 else None
            elif data.startswith(b"\x89PNG\r\n\x1a\n"):
                marker = data.find(b"eXIf")
                raw = _exif_datetime(data[marker + 4:]) if marker >= 0 else None
    except OSError:
        raw = None
    if raw:
        parsed = dt.datetime.strptime(raw, "%Y:%m:%d %H:%M:%S")
        evidence["capture_metadata"] = {"raw": raw, "source": "EXIF DateTimeOriginal_or_DateTime", "year": parsed.year, "month": parsed.month, "day": parsed.day}
        return evidence
    parsed_name = filenames.FilenameParser().parse(path.name)
    if parsed_name.historical_year is not None and parsed_name.historical_month is not None:
        evidence["recognized_filename"] = {"provenance": parsed_name.provenance.value, "year": parsed_name.historical_year, "month": parsed_name.historical_month, "day": parsed_name.historical_day}
    return evidence


def _date_from_evidence(evidence: dict[str, Any], provenance: Any) -> Any | None:
    if value := evidence["capture_metadata"]:
        return provenance.HistoricalDate(value["year"], value["month"], value["day"], provenance.DateProvenance.EMBEDDED_CAPTURE_METADATA, provenance.DateCertainty.EXACT)
    if value := evidence["recognized_filename"]:
        certainty = provenance.DateCertainty.EXACT if value["day"] is not None else provenance.DateCertainty.PARTIAL
        return provenance.HistoricalDate(value["year"], value["month"], value["day"], provenance.DateProvenance(value["provenance"]), certainty)
    return None


def _year_inventory(root: Path, year: int, archive_id: str, sequence: Any, hashes: Any) -> tuple[list[Any] | None, dict[str, str], str | None]:
    folder = root / f"{year:04d}"
    if not folder.is_dir(): return None, {}, f"destination inventory unavailable: {folder} does not exist"
    inventory, hash_index = [], {}
    parser = __import__("photoarchive_core.filenames", fromlist=["FilenameParser"]).FilenameParser()
    try:
        for item in sorted((p for p in folder.iterdir() if p.is_file()), key=lambda p: p.name.casefold()):
            parsed = parser.parse(item.name)
            if parsed.historical_year == year:
                bucket = sequence.SequenceBucket(archive_id, year, parsed.display_month)
                inventory.append(sequence.SequenceInventoryItem(bucket, item.name, parsed.is_finalized_name))
            digest, _ = hashes.sha256_file(item); hash_index[digest] = item.name
    except OSError as exc:
        return None, {}, f"destination inventory unavailable: {exc}"
    return inventory, hash_index, None


def plan_transfer(source_folder: str, archive_root: str, archive_id: str) -> list[dict[str, Any]]:
    """Plan image publications only; callers must separately authorize every physical stage."""
    core, error = _core()
    source, root = Path(source_folder), Path(archive_root)
    if error: return [{"validation_results": [error, "transfer_planning_blocked"]}]
    if not source.is_dir() or not root.is_dir() or not archive_id:
        return [{"validation_results": ["source folder, archive root, and archive_id are required", "transfer_planning_blocked"]}]
    filenames, operation_log, sequence = core
    import photoarchive_core.hashes as hashes
    import photoarchive_core.provenance as provenance
    by_year: dict[int, tuple[list[Any] | None, dict[str, str], str | None]] = {}
    reservations: list[Any] = []; results: list[dict[str, Any]] = []
    for path in sorted((p for p in source.iterdir() if p.is_file()), key=lambda p: p.name.casefold()):
        record: dict[str, Any] = {"source_filename": path.name, "source_path": str(path), "destination_year": None, "destination_folder": None, "proposed_filename": None, "duplicate_content": None, "collision_warnings": [], "capture_evidence": None, "transfer_hash_sha256": None, "postprocessing_hash_sha256": None, "postprocessing_hash_status": "unavailable_until_future_face_tagging", "validation_results": ["plan_only_no_copy_no_source_cleanup_no_rename"]}
        if path.suffix.casefold() in VIDEO_EXTENSIONS:
            record["validation_results"].append("video_handling_remains_existing_transfer_workflow"); results.append(record); continue
        if path.suffix.casefold() not in IMAGE_EXTENSIONS:
            record["validation_results"].append("unsupported_media_for_image_planning"); results.append(record); continue
        evidence = extract_capture_evidence(path, filenames); record["capture_evidence"] = evidence
        historical = _date_from_evidence(evidence, provenance)
        if historical is None:
            record["validation_results"].append("uncertain_date_requires_review"); results.append(record); continue
        record["destination_year"] = historical.year; record["destination_folder"] = str(root / f"{historical.year:04d}")
        if historical.year not in by_year: by_year[historical.year] = _year_inventory(root, historical.year, archive_id, sequence, hashes)
        inventory, known_hashes, inventory_error = by_year[historical.year]
        if inventory_error:
            record["validation_results"].append(inventory_error); results.append(record); continue
        digest, size = hashes.sha256_file(path); record["transfer_hash_sha256"] = digest; record["transfer_size_bytes"] = size
        if digest in known_hashes:
            record["duplicate_content"] = {"destination_filename": known_hashes[digest], "kind": "sha256_exact"}; record["validation_results"].append("duplicate_content_requires_review"); results.append(record); continue
        parsed = filenames.FilenameParser().parse(path.name)
        bucket = sequence.SequenceBucket(archive_id, historical.year, historical.month)
        if parsed.is_finalized_name and parsed.historical_year == historical.year and parsed.display_month == historical.month:
            if any(item.relative_path.casefold() == path.name.casefold() for item in inventory or []):
                record["collision_warnings"].append("compliant filename already exists in destination")
                record["validation_results"].append("collision_requires_review")
            else:
                record["proposed_filename"] = path.name; record["validation_results"].append("compliant_existing_filename_preserved")
                record["operation_event"] = _planned_event(record, operation_log)
            results.append(record)
            continue
        try:
            proposal = sequence.propose_canonical_sequence(bucket, inventory or [], reservations, historical, path.suffix, parsed.filename_description)
            record["proposed_filename"] = proposal.proposed_filename
            record["sequence_allocation_evidence"] = {"archive_id": archive_id, "year": bucket.year, "month": bucket.month, "sequence": proposal.sequence, "inventory_scope": str(root / f"{historical.year:04d}")}
            reservations.append(sequence.SequenceReservation(bucket, proposal.sequence, proposal.proposed_filename))
            record["operation_event"] = _planned_event(record, operation_log)
        except (ValueError, sequence.CollisionError, sequence.SequenceExhaustedError) as exc:
            record["collision_warnings"].append(str(exc)); record["validation_results"].append("proposal_blocked_requires_review")
        results.append(record)
    return results


def _planned_event(record: dict[str, Any], operation_log: Any) -> dict[str, Any]:
    event = operation_log.OperationEvent(str(uuid.uuid4()), str(uuid.uuid4()), dt.datetime.now(dt.timezone.utc), "PhotoRename/transfer-plan", operation_log.OperationType.PROPOSE_NAME, operation_log.Outcome.PLANNED, source=operation_log.FileEvidence(record["source_path"], None, record["transfer_hash_sha256"], record["transfer_size_bytes"]), destination=operation_log.FileEvidence(record["proposed_filename"], None, None, None, "physical destination not yet published"), evidence={"plan_only": True, "physical_transfer_occurred": False, "postprocessing_hash_status": record["postprocessing_hash_status"]})
    event.validate()
    return {"schema_version": event.schema_version, "event_id": event.event_id, "transaction_id": event.transaction_id, "operation_type": event.operation_type.value, "outcome": event.outcome.value, "plan_only": True, "physical_transfer_occurred": False}


def write_transfer_plan(path: str, plan: list[dict[str, Any]]) -> None:
    Path(path).write_text(json.dumps(plan, indent=2, sort_keys=True), encoding="utf-8")
