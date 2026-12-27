"""Opt-in, read-only comparison with PhotoArchiveCore; no rename APIs are used."""

from __future__ import annotations

import datetime as dt
import json
import os
import uuid
from pathlib import Path
from typing import Any

CORE_VERSION = "0.1.2"


def _core() -> tuple[Any | None, str | None]:
    try:
        import photoarchive_core as core
        if core.__version__ != CORE_VERSION:
            return None, f"PhotoArchiveCore {core.__version__} is incompatible; expected {CORE_VERSION}"
        from photoarchive_core import filenames, operation_log, sequence
        return (filenames, operation_log, sequence), None
    except Exception as exc:
        return None, f"PhotoArchiveCore unavailable: {exc}"


def load_archive_context(path: str | None) -> tuple[dict[str, Any] | None, str | None]:
    """Load explicitly supplied JSON context; never infer an empty archive."""
    if not path:
        return None, "archive inventory context is required for Core allocation"
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"archive inventory context is unavailable: {exc}"
    if not isinstance(value, dict) or not isinstance(value.get("archive_id"), str) or not value["archive_id"]:
        return None, "archive inventory context requires archive_id"
    if not isinstance(value.get("inventory"), list) or not isinstance(value.get("reservations", []), list):
        return None, "archive inventory context requires inventory and optional reservations lists"
    return value, None


def _existing_proposal(folder: Path, filename: str, names: set[str]) -> str:
    created = dt.datetime.fromtimestamp(os.path.getctime(folder / filename))
    base, extension = created.strftime("%Y%m%d_%H%M%S"), Path(filename).suffix
    candidate, suffix = base + extension, 1
    while candidate.casefold() in names and candidate.casefold() != filename.casefold():
        candidate, suffix = f"{base}_{suffix}{extension}", suffix + 1
    return candidate


def _build_core_state(context: dict[str, Any], sequence: Any) -> tuple[list[Any], list[Any]]:
    inventory, reservations = [], []
    for item in context["inventory"]:
        if not isinstance(item, dict):
            raise ValueError("inventory item must be an object")
        bucket = sequence.SequenceBucket(context["archive_id"], int(item["year"]), item.get("month"))
        inventory.append(sequence.SequenceInventoryItem(bucket, str(item["relative_path"]), bool(item.get("trusted_monthly_sequence", True))))
    for item in context.get("reservations", []):
        if not isinstance(item, dict):
            raise ValueError("reservation item must be an object")
        bucket = sequence.SequenceBucket(context["archive_id"], int(item["year"]), item.get("month"))
        reservations.append(sequence.SequenceReservation(bucket, int(item["sequence"]), str(item["relative_path"])))
    return inventory, reservations


def shadow_compare(folder_path: str, archive_context_path: str | None = None, events_dir: str | None = None) -> list[dict[str, Any]]:
    """Return comparison records only. Files, metadata, and application state are never changed."""
    folder = Path(folder_path)
    core, core_error = _core()
    context, context_error = load_archive_context(archive_context_path)
    names = {path.name.casefold() for path in folder.iterdir() if path.is_file()}
    results: list[dict[str, Any]] = []
    if core and context:
        filenames, operation_log, sequence = core
        try:
            inventory, reservations = _build_core_state(context, sequence)
        except (KeyError, TypeError, ValueError) as exc:
            context_error, inventory, reservations = f"invalid archive inventory context: {exc}", [], []
    else:
        filenames = operation_log = sequence = None
        inventory = reservations = []
    for path in sorted((p for p in folder.iterdir() if p.is_file()), key=lambda item: item.name.casefold()):
        existing = _existing_proposal(folder, path.name, names)
        record: dict[str, Any] = {
            "original_filename": path.name,
            "existing_photorename_proposal": existing,
            "core_proposal": None,
            "date_provenance": "unavailable",
            "capture_evidence": {"capture_metadata": "unread", "filesystem_creation_timestamp": dt.datetime.fromtimestamp(os.path.getctime(path)).isoformat()},
            "sequence_allocation_evidence": None,
            "collision_warnings": [],
            "validation_results": ["shadow_only_no_physical_rename"],
        }
        if core_error:
            record["validation_results"].append(core_error)
        elif context_error:
            record["validation_results"].append(context_error)
        else:
            parsed = filenames.FilenameParser().parse(path.name)
            record["date_provenance"] = parsed.provenance.value
            if parsed.historical_year is None:
                record["validation_results"].append("unknown_date_retains_original_filename")
            else:
                bucket = sequence.SequenceBucket(context["archive_id"], parsed.historical_year, parsed.display_month)
                try:
                    proposal = sequence.propose_canonical_sequence(bucket, inventory, reservations, parsed.historical_date, parsed.extension, parsed.filename_description)
                    record["core_proposal"] = proposal.proposed_filename
                    record["sequence_allocation_evidence"] = {"archive_id": bucket.archive_id, "year": bucket.year, "month": bucket.month, "sequence": proposal.sequence, "inventory_context": archive_context_path}
                    reservations.append(sequence.SequenceReservation(bucket, proposal.sequence, proposal.proposed_filename))
                    names.add(proposal.proposed_filename.casefold())
                except (ValueError, sequence.CollisionError, sequence.SequenceExhaustedError) as exc:
                    record["collision_warnings"].append(str(exc))
                    record["validation_results"].append("core_proposal_blocked")
        results.append(record)
    if events_dir:
        _write_shadow_events(events_dir, folder, results)
    return results


def _write_shadow_events(events_dir: str, source_folder: Path, results: list[dict[str, Any]]) -> None:
    destination = Path(events_dir).resolve()
    source = source_folder.resolve()
    if destination == source or source in destination.parents:
        raise ValueError("shadow event directory must be external to the selected folder")
    destination.mkdir(parents=True, exist_ok=True)
    output = destination / "photorename_shadow_proposals.jsonl"
    with output.open("a", encoding="utf-8") as stream:
        for result in results:
            record = {"schema_version": "photoarchive.operation/v1", "event_id": str(uuid.uuid4()), "transaction_id": str(uuid.uuid4()), "application": "PhotoRename/shadow", "operation_type": "propose_name", "outcome": "planned", "shadow_only": True, "physical_rename_occurred": False, "comparison": result}
            stream.write(json.dumps(record, sort_keys=True) + "\n")


def format_comparisons(records: list[dict[str, Any]]) -> str:
    return "\n".join(json.dumps(record, sort_keys=True) for record in records)
