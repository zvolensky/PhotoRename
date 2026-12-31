"""Configured daily media workflow; production execution is intentionally disabled."""
from __future__ import annotations

import json
import html
import ntpath
import shutil
import smtplib
import subprocess
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from photoarchive_shadow import _core
from photoarchive_transfer_execute import _append, _prepare_log, execute_transfer_plan
from photoarchive_transfer_plan import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, plan_transfer, write_transfer_plan
from photoarchive_transfer_plan import _normalized_pixels


class ProductionExecutionDisabled(RuntimeError):
    """Raised before any production path, credential, or source can be touched."""


def _inside(path: str | Path, root: str | Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def _event(record: dict[str, Any], transaction_id: str, outcome: str, reason: str | None = None) -> dict[str, Any]:
    core, error = _core()
    if error:
        raise RuntimeError(error)
    _, operations, _ = core
    source = operations.FileEvidence(record.get("source_path"), None, record.get("transfer_hash_sha256"), record.get("transfer_size_bytes"), None)
    destination = operations.FileEvidence(record.get("destination_path"), None, None, None, "not published")
    event = operations.OperationEvent(
        str(uuid.uuid4()), transaction_id, datetime.now(timezone.utc), "PhotoRename/daily-transfer",
        operations.OperationType.PROPOSE_NAME, operations.Outcome(outcome), source=source, destination=destination,
        evidence={"correlation_id": record["correlation_id"], "media_kind": record.get("media_kind"), "reason": reason},
    )
    event.validate()
    return {"schema_version": event.schema_version, "event_id": event.event_id, "transaction_id": transaction_id,
            "correlation_id": record["correlation_id"], "recorded_at_utc": event.recorded_at_utc.isoformat(),
            "application": event.application, "operation_type": event.operation_type.value, "outcome": event.outcome.value,
            "source": {"path": source.observed_path, "sha256": source.sha256, "size": source.size},
            "destination": {"path": destination.observed_path, "sha256": None, "size": None,
                            "unavailable_reason": destination.unavailable_reason}, "evidence": dict(event.evidence)}


def plan_videos(source_root: str, video_root: str, transaction_id: str) -> list[dict[str, Any]]:
    """Preserve the old flat, original-filename video destination behavior."""
    from photoarchive_core.hashes import sha256_file
    source, destination_root = Path(source_root), Path(video_root)
    records: list[dict[str, Any]] = []
    for path in sorted((item for item in source.rglob("*") if item.is_file()), key=lambda item: str(item.relative_to(source)).casefold()):
        if path.suffix.casefold() not in VIDEO_EXTENSIONS:
            continue
        relative = str(path.relative_to(source))
        if any(part.casefold() == "quick share" for part in path.relative_to(source).parts):
            continue
        record = {"transaction_id": transaction_id, "correlation_id": str(uuid.uuid4()), "media_kind": "video",
                  "source_filename": path.name, "source_relative_path": relative, "source_path": str(path),
                  "destination_year": None, "destination_folder": str(destination_root),
                  "destination_path": str(destination_root / path.name), "proposed_filename": path.name,
                  "duplicate_content": None, "collision_warnings": [], "capture_evidence": {"preserved_original_filename": path.name},
                  "postprocessing_hash_sha256": None, "postprocessing_hash_status": "not_applicable_video",
                  "validation_results": ["preserve_existing_video_transfer_behavior"]}
        digest, size = sha256_file(path)
        record["transfer_hash_sha256"], record["transfer_size_bytes"] = digest, size
        target = Path(record["destination_path"])
        if target.exists():
            target_digest, target_size = sha256_file(target)
            record["duplicate_content"] = {"destination_path": str(target), "matches": [str(target)] if (target_digest, target_size) == (digest, size) else [], "kind": "sha256_exact" if (target_digest, target_size) == (digest, size) else "destination_name_collision", "description": "identical file bytes (SHA-256)" if (target_digest, target_size) == (digest, size) else "destination name collision"}
            record["validation_results"].append("video_destination_requires_review")
        record["operation_event"] = _event(record, transaction_id, "planned")
        records.append(record)
    return records


def _append_proposals(path: str, plan: list[dict[str, Any]]) -> None:
    for record in plan:
        if event := record.get("operation_event"):
            _append(path, event)


def _trusted_transfer_hashes(log_directory: str, archive_root: str, allow_current_observations: bool = False) -> dict[str, list[dict[str, Any]]]:
    """Use prior verified pre-tag hashes only when their destination remains in this archive."""
    trusted: dict[str, list[dict[str, Any]]] = {}
    directory = Path(log_directory)
    if not directory.is_dir():
        return trusted
    observations={}
    for log in directory.glob("*.jsonl"):
        try:
            for line in log.read_text(encoding="utf-8").splitlines():
                item=json.loads(line)
                if allow_current_observations and item.get("operation_type")=="integrity_check" and item.get("outcome")=="observed" and item.get("evidence",{}).get("approved_current_integrity_observation") is True: observations.setdefault(item.get("correlation_id"),[]).append(item)
        except (OSError, ValueError): continue
    for log in directory.glob("*.jsonl"):
        try:
            for line in log.read_text(encoding="utf-8").splitlines():
                item = json.loads(line)
                digest = item.get("evidence", {}).get("verified_transfer_hash_sha256")
                destination = item.get("destination", {}).get("path")
                if item.get("operation_type") == "copy" and item.get("outcome") == "succeeded" and not item.get("evidence",{}).get("duplicate_cleanup") and isinstance(digest, str) and destination and _inside(destination, archive_root):
                    backup=item.get("evidence",{}).get("verified_backup") or {}; related=[obs for obs in observations.get(item.get("correlation_id"),[]) if obs.get("parent_event_id")==item.get("event_id") and obs.get("destination",{}).get("path")==destination and obs.get("evidence",{}).get("original_success_event_id")==item.get("event_id") and obs.get("evidence",{}).get("original_backup_sha256")==digest and obs.get("evidence",{}).get("original_backup_size")==item.get("source",{}).get("size")]
                    post_hash=related[0].get("evidence",{}).get("postprocessing_hash_sha256") if len(related)==1 else None
                    trusted.setdefault(digest, []).append({"destination_path":destination,"backup_path":backup.get("path"),"source_hash_sha256":digest,"source_size_bytes":item.get("source",{}).get("size"),"post_tag_hash_sha256":post_hash,"prior_operation_type":item.get("operation_type"),"prior_outcome":item.get("outcome"),"prior_event_id":item.get("event_id"),"prior_transaction_id":item.get("transaction_id"),"prior_correlation_id":item.get("correlation_id")})
        except (OSError, ValueError):
            continue
    return trusted

def build_current_integrity_observation(success_event: dict[str,Any], backup_path: str, approval_reference: str) -> dict[str,Any]:
    """Build, but do not persist, an explicitly approved current-integrity observation."""
    if success_event.get("operation_type")!="copy" or success_event.get("outcome")!="succeeded" or success_event.get("evidence",{}).get("duplicate_cleanup"): raise ValueError("only ordinary successful COPY events may be observed")
    if not approval_reference or not isinstance(backup_path,str) or not backup_path: raise ValueError("approval reference and backup path are required")
    destination=Path(success_event.get("destination",{}).get("path","")); backup=Path(backup_path)
    if not destination.is_file() or not backup.is_file(): raise ValueError("current destination and original backup are required")
    from photoarchive_core.hashes import sha256_file
    backup_hash,backup_size=sha256_file(backup); current_hash,current_size=sha256_file(destination)
    expected_hash=success_event.get("evidence",{}).get("verified_transfer_hash_sha256"); expected_size=success_event.get("source",{}).get("size")
    if (backup_hash,backup_size)!=(expected_hash,expected_size): raise ValueError("original backup does not match recorded transfer evidence")
    if _normalized_pixels(backup) is None or _normalized_pixels(backup)!=_normalized_pixels(destination): raise ValueError("current destination pixels do not match the independently backed-up original")
    event_id=str(uuid.uuid4()); now=datetime.now(timezone.utc).isoformat()
    return {"schema_version":"photoarchive.operation/v1","event_id":event_id,"transaction_id":success_event["transaction_id"],"correlation_id":success_event["correlation_id"],"parent_event_id":success_event["event_id"],"recorded_at_utc":now,"application":"PhotoRename/daily-transfer","operation_type":"integrity_check","outcome":"observed","integrity_status":"verified_current_observation","destination":{"path":str(destination),"sha256":current_hash,"size":current_size},"evidence":{"approved_current_integrity_observation":True,"approval_reference":approval_reference,"original_success_event_id":success_event["event_id"],"original_transaction_id":success_event["transaction_id"],"original_correlation_id":success_event["correlation_id"],"original_backup_path":str(backup),"original_backup_sha256":backup_hash,"original_backup_size":backup_size,"verified_transfer_hash_sha256":expected_hash,"postprocessing_hash_sha256":current_hash,"pixel_proof":"exact orientation-normalized supported single-frame pixels"}}

def _prior_standalone_rename_candidates(log_directory: str) -> dict[str,list[str]]:
    candidates={}; directory=Path(log_directory)
    if not directory.is_dir(): return candidates
    for log in directory.glob("*.jsonl"):
        try:
            for line in log.read_text(encoding="utf-8").splitlines():
                item=json.loads(line)
                if item.get("application")!="PhotoRename/standalone" or item.get("outcome")!="succeeded": continue
                source=Path(item.get("source",{}).get("path","")).name; destination=item.get("destination",{}).get("path")
                if source and destination: candidates.setdefault(source,[]).append(destination)
        except (OSError,ValueError): continue
    return candidates


def prepare_daily_plan(config: dict[str, Any]) -> tuple[str, Path, list[dict[str, Any]]]:
    """Create a transaction-specific, non-mutating plan for pilot or production review."""
    transaction_id = str(uuid.uuid4())
    source_root, archive_root, video_root = config["source_root"], config["archive_root"], config["video_root"]
    authorization=config.get("authorization",{})
    trusted = _trusted_transfer_hashes(str(Path(config["operations_log"]).parent), archive_root, bool(authorization.get("allow_approved_current_integrity_observations",False)))
    candidates=_prior_standalone_rename_candidates(str(Path(config["operations_log"]).parent))
    plan = [record for record in plan_transfer(source_root, archive_root, config["archive_uuid"], transaction_id, trusted, bool(authorization.get("allow_creation_date_fallback",False)), bool(authorization.get("allow_historical_pixel_matches",False)), candidates, authorization.get("duplicate_scan_limit"))
            if Path(record.get("source_path", "")).suffix.casefold() not in VIDEO_EXTENSIONS]
    for record in plan:
        record["media_kind"] = "image"
    plan.extend(plan_videos(source_root, video_root, transaction_id))
    plan_path = Path(config["plan_location"]).with_name(f"{Path(config['plan_location']).stem}.{transaction_id}.json")
    write_transfer_plan(plan_path, plan)
    return transaction_id, plan_path, plan


def _apply_supervised_limit(plan: list[dict[str, Any]], authorization: dict[str, Any]) -> None:
    allowed = authorization.get("allowed_source_relative_paths")
    maximum = int(authorization.get("supervised_max_files", 0))
    if not isinstance(allowed, list) or not 1 <= maximum <= 3 or len(allowed) > maximum:
        raise ValueError("production execution requires 1..3 explicitly allowed source-relative paths")
    allowed_set = set(allowed)
    selected = 0
    for record in plan:
        eligible = bool(record.get("proposed_filename")) and not record.get("duplicate_content") and record.get("source_relative_path") in allowed_set
        if eligible and selected < maximum:
            record["execution_approved"] = True; selected += 1
        else:
            record["execution_approved"] = False
            if record.get("source_relative_path") in allowed_set and not eligible:
                record["validation_results"].append("explicit_selection_is_not_eligible")
            elif record.get("proposed_filename") and not record.get("duplicate_content"):
                record["validation_results"].append("outside_supervised_limit")
    if selected != len(allowed_set):
        raise ValueError("one or more explicitly allowed files are unavailable, duplicate, colliding, or uncertain")


def _apply_unattended_policy(plan: list[dict[str, Any]], allow_duplicate_cleanup: bool = False, allow_historical_cleanup: bool = False) -> None:
    """Approve only unambiguous planned images or legacy-compatible videos."""
    for record in plan:
        duplicate=record.get("duplicate_content") or {}
        duplicate_approved = allow_duplicate_cleanup and (duplicate.get("kind") == "sha256_exact" or (allow_historical_cleanup and duplicate.get("kind") == "sha256_exact_pre_tag_history_pixel_verified" and duplicate.get("historical_pixel_verified") is True)) and bool(record.get("destination_path"))
        approved = duplicate_approved or (
            record.get("media_kind") in {"image", "video"}
            and bool(record.get("proposed_filename"))
            and bool(record.get("source_path"))
            and bool(record.get("transfer_hash_sha256"))
            and isinstance(record.get("transfer_size_bytes"), int)
            and not record.get("duplicate_content")
            and not record.get("collision_warnings")
            and "quick_share_excluded" not in record.get("validation_results", [])
        )
        record["execution_approved"] = approved
        if not approved:
            record.setdefault("validation_results", []).append("unattended_policy_requires_review")


def _require_unattended_capacity(plan: list[dict[str, Any]], config: dict[str, Any]) -> None:
    """Fail before publication if backup, archive, or log storage is not available."""
    authorization = config["authorization"]
    minimum = authorization["minimum_free_bytes"]
    required = sum(record["transfer_size_bytes"] for record in plan if record.get("execution_approved"))
    destinations = (Path(config["archive_root"]), Path(config["backup_root"]), Path(config["operations_log"]).parent)
    for location in destinations:
        try:
            if shutil.disk_usage(location).free < required + minimum:
                raise RuntimeError(f"insufficient free space at required durable location: {location}")
        except OSError as exc:
            raise RuntimeError(f"unable to verify durable storage at required location: {location}") from exc
    try:
        _prepare_log(config["operations_log"])
    except OSError as exc:
        raise RuntimeError("operations log is unavailable before publication") from exc


def _integrity_event(execution_event: dict[str, Any], transaction_id: str, post_hash: str | None, post_size: int | None,
                     status: str, details: dict[str, Any]) -> dict[str, Any]:
    core, error = _core()
    if error:
        raise RuntimeError(error)
    _, operations, _ = core
    destination = operations.FileEvidence(execution_event["destination"]["path"], None, post_hash, post_size, None if post_hash else "post-processing unavailable")
    event = operations.OperationEvent(
        str(uuid.uuid4()), transaction_id, datetime.now(timezone.utc), "PhotoRename/daily-transfer",
        operations.OperationType.INTEGRITY_CHECK, operations.Outcome.OBSERVED, destination=destination,
        parent_event_id=execution_event["event_id"], integrity_status=operations.IntegrityStatus(status),
        evidence={"correlation_id": execution_event["correlation_id"], "verified_transfer_hash_sha256": execution_event["evidence"]["verified_transfer_hash_sha256"], **details},
    )
    event.validate()
    return {"schema_version": event.schema_version, "event_id": event.event_id, "transaction_id": transaction_id,
            "correlation_id": execution_event["correlation_id"], "parent_event_id": event.parent_event_id,
            "recorded_at_utc": event.recorded_at_utc.isoformat(), "application": event.application,
            "operation_type": event.operation_type.value, "outcome": event.outcome.value,
            "integrity_status": event.integrity_status.value,
            "destination": {"path": destination.observed_path, "sha256": destination.sha256, "size": destination.size},
            "evidence": dict(event.evidence)}


def run_face_tagging(events: list[dict[str, Any]], transaction_id: str, tagging: dict[str, Any], operations_log: str) -> list[dict[str, Any]]:
    """Run the configured existing tag_faces1 CLI only after verified image publication."""
    from photoarchive_core.hashes import sha256_file
    observations: list[dict[str, Any]] = []
    for event in events:
        if event.get("outcome") != "succeeded" or event.get("evidence", {}).get("media_kind") == "video" or event.get("evidence", {}).get("duplicate_cleanup"):
            continue
        destination = Path(event["destination"]["path"])
        command = [tagging["python_executable"], tagging["script_path"], str(destination)]
        try:
            run = subprocess.run(command, capture_output=True, text=True, check=False, timeout=int(tagging.get("timeout_seconds", 300)))
            digest, size = sha256_file(destination)
            status = "changed" if digest != event["evidence"]["verified_transfer_hash_sha256"] else "verified"
            details = {"face_tagging": "completed" if run.returncode == 0 else "failed", "face_exit_code": run.returncode,
                       "face_stdout": run.stdout[-1000:], "face_stderr": run.stderr[-1000:], "postprocessing_hash_sha256": digest}
            observation = _integrity_event(event, transaction_id, digest, size, status, details)
        except Exception as exc:
            observation = _integrity_event(event, transaction_id, None, None, "unreadable", {"face_tagging": "failed", "reason": str(exc), "postprocessing_hash_sha256": None})
        observations.append(observation)
        _append(operations_log, observation)
    return observations


def _terminal_copy_events(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """One terminal copy result per correlation; intermediate started events never affect counts."""
    terminal: dict[str, dict[str, Any]] = {}
    for event in events:
        if event.get("operation_type") != "copy" or event.get("outcome") not in {"succeeded", "failed", "blocked"}:
            continue
        correlation = event.get("correlation_id")
        if correlation:
            terminal[correlation] = event
    return terminal


# Display text only. Transfer eligibility and cleanup policy are decided elsewhere.
_REVIEW = {
    "date": ("Capture date unavailable",
             "PhotoRename could not determine when the photo was taken.",
             "Confirm the date in PhotoRename. Treat the file creation date only as an estimate."),
    "history": ("Previously transferred",
                "These originals match earlier transfers. The current archive copies still need verification because face tagging may have changed the files.",
                "Keep the originals until the current archive copies and backups are verified. Avoid importing them again."),
    "pixels": ("Previously transferred with matching image content",
               "The image matches the archived photo, but the file details may differ.",
               "Check the backup and file details before removing the original."),
    "archive": ("Exact archive matches", "The files match byte for byte.",
                "Verify the backup before removing any source copy. Leave the archive copy in place."),
    "incoming": ("Identical incoming files", "These files match within this batch.",
                 "Choose one copy to import. Keep the others until the transfer and backup are verified."),
    "candidate": ("Possible earlier rename", "A rename record points to a possible match.",
                  "Compare the original with the listed file before importing another copy."),
    "scan": ("Archive search incomplete", "The duplicate check could not finish.",
             "Check archive access and retry the search before importing."),
    "collision": ("Filename conflict", "A safe destination name could not be assigned.",
                  "Review the proposed name in PhotoRename. Do not overwrite an existing file."),
    "excluded": ("Quick Share excluded", "The daily transfer skips this folder.",
                 "Move files you want to import to an included folder."),
    "changed": ("Source changed during transfer", "The source changed after planning.",
                "Wait for syncing to finish and retry the transfer."),
    "failed": ("Transfer failed", "The transfer did not finish.",
               "Check the source and destination before retrying."),
    "cleanup": ("Source cleanup failed", "The original could not be removed safely.",
                "Check the archive and backup before retrying cleanup."),
    "other": ("Manual review needed", "The transfer could not be approved automatically.",
              "Review the file in PhotoRename before importing it."),
}


def _review_row(record, terminal, cleanup_failed):
    source = record.get("source_relative_path") or record.get("source_filename") or "Unknown file"
    flags = record.get("validation_results") or []
    duplicate = record.get("duplicate_content") or {}
    matches = duplicate.get("matches") or [duplicate.get("destination_path") or record.get("destination_path")]
    if terminal and terminal.get("outcome") == "failed":
        reason = str(terminal.get("evidence", {}).get("reason", "")).lower().replace("_", " ")
        key = "changed" if "source changed" in reason else "cleanup" if cleanup_failed else "failed"
    elif "prior_standalone_rename_candidate_requires_review" in flags:
        key, matches = "candidate", record.get("prior_rename_candidates") or []
    elif "archive_duplicate_scan_incomplete_requires_review" in flags:
        key = "scan"
    elif duplicate:
        key = {
            "sha256_exact_pre_tag_history": "history",
            "sha256_exact_pre_tag_history_pixel_verified": "pixels",
            "sha256_exact_incoming_batch": "incoming",
            "sha256_exact": "archive",
        }.get(duplicate.get("kind"), "other")
    elif record.get("collision_warnings"):
        key = "collision"
    elif "uncertain_date_requires_review" in flags:
        key = "date"
        estimate = (record.get("capture_evidence") or {}).get("creation_date_fallback") or {}
        if isinstance(estimate, dict) and estimate.get("local_timestamp"):
            source += f" (estimated from file creation: {estimate['local_timestamp'][:10]})"
    elif "quick_share_excluded" in flags:
        key = "excluded"
    else:
        key = "other"
    return key, (source, [str(m) for m in matches if m and (key != "incoming" or m != source)])


def _review_table(key, items):
    column = {"incoming": "Other incoming file", "candidate": "Possible match",
              "history": "Recorded archive file", "pixels": "Archived file",
              "archive": "Archived file"}.get(key)
    if not column:
        return "", ("Source file",), [(source,) for source, _ in items]
    folders = {ntpath.dirname(path) for _, paths in items for path in paths}
    folder = next(iter(folders)) if len(folders) == 1 and key != "incoming" else ""
    rows = [(source, "; ".join(ntpath.basename(p) if folder else p for p in paths) or "Unavailable")
            for source, paths in items]
    return folder, ("Source file", column), rows


def _mail_table(headers, rows):
    style = "text-align:left;padding:8px;border-bottom:1px solid #ddd;overflow-wrap:anywhere;word-break:break-word"
    def row(tag, values):
        return "<tr>" + "".join(f'<{tag} style="{style}">{html.escape(v)}</{tag}>' for v in values) + "</tr>"
    return ('<table style="width:100%;table-layout:fixed;border-collapse:collapse">'
            + row("th", headers) + "".join(row("td", values) for values in rows) + "</table>")


def _display_time(value: str | None) -> str:
    if not value:
        return "unavailable"
    try:
        return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %I:%M:%S %p %Z")
    except ValueError:
        return value


def render_operational_summary(summary: dict[str, Any], plan: list[dict[str, Any]] | None = None) -> tuple[str, str]:
    status, text, _ = _render_mail(summary, plan)
    return status, text


def _render_mail(summary, plan):
    """Render both email formats from the same grouped records."""
    plan = plan or []
    terminals = _terminal_copy_events(summary.get("events", []))
    by_correlation = {record.get("correlation_id"): record for record in plan if record.get("correlation_id")}
    succeeded = [event for event in terminals.values() if event.get("outcome") == "succeeded"]
    published_succeeded = [event for event in succeeded if not event.get("evidence", {}).get("duplicate_cleanup")]
    duplicate_cleaned = [event for event in succeeded if event.get("evidence", {}).get("duplicate_cleanup")]
    failed = [event for event in terminals.values() if event.get("outcome") == "failed"]
    reviewed = [record for record in plan if record.get("correlation_id") not in {event.get("correlation_id") for event in succeeded}]
    pictures = [event for event in published_succeeded if event.get("evidence", {}).get("media_kind") != "video"]
    videos = [event for event in published_succeeded if event.get("evidence", {}).get("media_kind") == "video"]
    cleanup_authorized = summary.get("source_deletion") in {"production_verified_backup_then_cleanup", "simulated_verified_disposable_only"}
    cleanup_deleted = [event for event in succeeded if cleanup_authorized and event.get("evidence", {}).get("verified_backup") and not Path(event["source"]["path"]).exists()]
    cleanup_failures = [event for event in failed if cleanup_authorized and event.get("evidence", {}).get("verified_backup")]
    groups = {}
    for record in reviewed:
        terminal = terminals.get(record.get("correlation_id"))
        key, row = _review_row(record, terminal, terminal in cleanup_failures)
        groups.setdefault(key, []).append(row)
    deferred = sum(1 for record in reviewed
                   if terminals.get(record.get("correlation_id"), {}).get("outcome") != "failed")
    tag_failed = [item for item in summary.get("post_tag_observations", []) if item.get("evidence", {}).get("face_tagging") != "completed"]
    tag_completed = len(summary.get("post_tag_observations", [])) - len(tag_failed)
    failures = bool(failed or tag_failed)
    review_required = bool(groups)
    if not plan and not succeeded and not failed:
        status = "NO MEDIA"
    elif failures:
        status = "ERRORS"
    elif review_required:
        status = "REVIEW REQUIRED"
    else:
        status = "OK"
    started, finished = summary.get("started_at_utc"), summary.get("finished_at_utc")
    elapsed = "unavailable"
    try:
        elapsed = str(datetime.fromisoformat(finished) - datetime.fromisoformat(started))
    except (TypeError, ValueError):
        pass
    lines = [
        f"PhotoArchiveCore Daily Media Transfer [{status}]",
        f"Started: {_display_time(started)}",
        f"Completed: {_display_time(finished)} (elapsed {elapsed})",
        f"Discovered: {len(plan)}; attempted: {len(succeeded) + len(failed)}",
        f"Pictures copied: {len(pictures)}; videos copied: {len(videos)}; exact duplicates cleaned: {len(duplicate_cleaned)}",
        f"Verified originals backed up: {len([event for event in succeeded if event.get('evidence', {}).get('verified_backup')])}",
        f"Verified source deletions: {len(cleanup_deleted)}; cleanup failures: {len(cleanup_failures)}",
        f"Deferred for review: {deferred}; transfer failures: {len(failed) - len(cleanup_failures)}",
        f"Face tagging: completed {tag_completed}; failed {len(tag_failed)}",
    ]
    color = {"OK": "#18794e", "REVIEW REQUIRED": "#9a6700", "ERRORS": "#b42318", "NO MEDIA": "#475467"}[status]
    parts = ['<html><body style="font-family:Segoe UI,Arial,sans-serif;color:#344054;line-height:1.45;overflow-wrap:anywhere">',
             f'<h2 style="color:{color}">{html.escape(lines[0])}</h2>',
             "<p>" + "<br>".join(html.escape(line) for line in lines[1:]) + "</p>"]
    if summary.get("notification_test"):
        disclaimer = "This is a standalone SMTP transport test only. No media workflow was run."
        lines.insert(0, disclaimer)
        parts.insert(1, f"<p><strong>{disclaimer}</strong></p>")
    completed = []
    for event in sorted(published_succeeded, key=lambda item: (item.get("source", {}).get("path", "").casefold(), item.get("correlation_id", ""))):
        record = by_correlation.get(event.get("correlation_id"), {})
        source = record.get("source_relative_path", Path(event["source"]["path"]).name)
        published = ntpath.basename(event["destination"]["path"])
        estimated = " (date estimated from file creation)" if (record.get("capture_evidence") or {}).get("creation_date_fallback") else ""
        completed.append((source, published + estimated))
    lines.extend(["", "Completed files:"])
    parts.append("<h3>Completed files</h3>")
    if completed:
        lines.extend(f"- {source} -> {target}" for source, target in completed)
        parts.append(_mail_table(("Source file", "Published file"), completed))
    else:
        lines.append("- none")
        parts.append("<p>None</p>")
    if groups:
        heading = f"Exceptions ({len(reviewed)})"
        lines.extend(["", heading])
        parts.append(f"<h2>{heading}</h2>")
    for key, items in groups.items():
        title, why, action = _REVIEW[key]
        heading = f"{title} ({len(items)})"
        folder, headers, rows = _review_table(key, items)
        lines.extend(["", heading, why])
        parts.append(f'<h3 style="color:{color}">{heading}</h3><p>{why}</p>')
        if folder:
            label = f"Archive folder: {folder}"
            lines.append(label)
            parts.append(f"<p>{html.escape(label)}</p>")
        if len(headers) > 1:
            lines.append(" -> ".join(headers))
        lines.extend("- " + " -> ".join(row) for row in rows)
        lines.append(f"Next step: {action}")
        parts.extend([_mail_table(headers, rows), f"<p><strong>Next step</strong> — {action}</p>"])
    parts.append("</body></html>")
    return status, "\n".join(lines), "".join(parts)


def send_summary(summary: dict[str, Any], notification: dict[str, Any], plan: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Send a concise operational summary; detailed JSON remains in external audit records."""
    status, body, markup = _render_mail(summary, plan)
    mode = notification.get("mode", "simulated")
    if mode == "simulated":
        target = Path(notification["output_path"]); target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
        return {"mode": mode, "outcome": "simulated_sent", "path": str(target)}
    if mode != "smtp":
        return {"mode": mode, "outcome": "disabled"}
    credentials = Path(notification["credentials_path"])
    settings: dict[str, str] = {}
    # Existing Optimum credential files may carry a UTF-8 BOM.  utf-8-sig
    # accepts both BOM and ordinary UTF-8 without changing credential values.
    for line in credentials.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1); settings[key.strip()] = value.strip()
    required = ("OPTIMUM_SMTP_HOST", "OPTIMUM_SMTP_PORT", "OPTIMUM_USERNAME", "OPTIMUM_PASSWORD")
    if any(not settings.get(key) for key in required):
        raise ValueError("SMTP credential configuration is incomplete")
    port = int(settings["OPTIMUM_SMTP_PORT"])
    if not 1 <= port <= 65535:
        raise ValueError("SMTP port is invalid")
    is_test = bool(summary.get("notification_test"))
    message = EmailMessage()
    message["From"] = notification["from"]
    message["To"] = notification["to"]
    message["Subject"] = f"PhotoArchiveCore Daily Media Transfer [{status}]" + (" [TEST]" if is_test else "")
    message.set_content(body)
    message.add_alternative(markup, subtype="html")
    with smtplib.SMTP(settings["OPTIMUM_SMTP_HOST"], port, timeout=30) as smtp:
        smtp.starttls(); smtp.login(settings["OPTIMUM_USERNAME"], settings["OPTIMUM_PASSWORD"])
        smtp.send_message(message)
    return {"mode": mode, "outcome": "sent"}


def _notification_event(transaction_id: str, outcome: str, notification: dict[str, Any]) -> dict[str, Any]:
    core, error = _core()
    if error:
        raise RuntimeError(error)
    _, operations, _ = core
    event = operations.OperationEvent(
        str(uuid.uuid4()), transaction_id, datetime.now(timezone.utc), "PhotoRename/daily-transfer",
        operations.OperationType.INDEX, operations.Outcome.OBSERVED if outcome != "failed" else operations.Outcome.FAILED,
        evidence={"notification": dict(notification)},
    )
    event.validate()
    return {"schema_version": event.schema_version, "event_id": event.event_id, "transaction_id": transaction_id,
            "recorded_at_utc": event.recorded_at_utc.isoformat(), "application": event.application,
            "operation_type": event.operation_type.value, "outcome": event.outcome.value, "evidence": dict(event.evidence)}


def run_daily_transfer(config: dict[str, Any]) -> dict[str, Any]:
    """Execute a pilot or separately authorized, bounded production transfer."""
    authorization = config["authorization"]
    started_at = datetime.now(timezone.utc)
    if authorization["mode"] in {"production", "unattended_production"} and authorization.get("execution_enabled") is not True:
        raise ProductionExecutionDisabled("production execution is disabled pending separate authorization")
    transaction_id, plan_path, plan = prepare_daily_plan(config)
    if authorization["mode"] == "production":
        _apply_supervised_limit(plan, authorization)
        write_transfer_plan(plan_path, plan)
    elif authorization["mode"] == "unattended_production":
        _apply_unattended_policy(plan, bool(authorization.get("allow_duplicate_source_cleanup", False)), bool(authorization.get("allow_historical_duplicate_cleanup", False)))
        _require_unattended_capacity(plan, config)
        write_transfer_plan(plan_path, plan)
    _append_proposals(config["operations_log"], plan)
    simulate_deletion = bool(authorization.get("simulate_verified_source_deletion", False))
    source_root, archive_root, video_root = config["source_root"], config["archive_root"], config["video_root"]
    production_mode = authorization["mode"] in {"production", "unattended_production"}
    delete_sources = production_mode or simulate_deletion
    events = execute_transfer_plan(plan, archive_root, config["synthetic_test_root"], config["operations_log"],
                                   retain_sources=not delete_sources, transaction_id=transaction_id,
                                   destination_roots=[archive_root, video_root], allow_videos=True,
                                   execution_mode="production" if production_mode else authorization["mode"], backup_root=config.get("backup_root"),source_roots=[source_root],
                                   allow_duplicate_source_cleanup=bool(authorization.get("allow_duplicate_source_cleanup", False)), allow_historical_duplicate_cleanup=bool(authorization.get("allow_historical_duplicate_cleanup", False)))
    observations = run_face_tagging(events, transaction_id, config["tagging"], config["operations_log"])
    summary = {"transaction_id": transaction_id, "mode": authorization["mode"], "plan_path": str(plan_path), "operations_log": config["operations_log"], "started_at_utc": started_at.isoformat(), "finished_at_utc": datetime.now(timezone.utc).isoformat(),
               "events": events, "post_tag_observations": observations,
               "source_deletion": "production_verified_backup_then_cleanup" if production_mode else ("simulated_verified_disposable_only" if simulate_deletion else "retained")}
    try:
        summary["notification"] = send_summary(summary, config["notification"], plan)
    except Exception as exc:
        summary["notification"] = {"mode": config["notification"].get("mode"), "outcome": "failed", "reason": str(exc)}
    summary["notification_event"] = _notification_event(transaction_id, summary["notification"]["outcome"], summary["notification"])
    _append(config["operations_log"], summary["notification_event"])
    return summary
