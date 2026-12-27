"""Configured daily media workflow; production execution is intentionally disabled."""
from __future__ import annotations

import json
import shutil
import smtplib
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from photoarchive_shadow import _core
from photoarchive_transfer_execute import _append, execute_transfer_plan
from photoarchive_transfer_plan import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, plan_transfer, write_transfer_plan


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
            record["duplicate_content"] = {"destination_path": str(target), "kind": "sha256_exact" if (target_digest, target_size) == (digest, size) else "destination_name_collision"}
            record["validation_results"].append("video_destination_requires_review")
        record["operation_event"] = _event(record, transaction_id, "planned")
        records.append(record)
    return records


def _append_proposals(path: str, plan: list[dict[str, Any]]) -> None:
    for record in plan:
        if event := record.get("operation_event"):
            _append(path, event)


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
        if event.get("outcome") != "succeeded" or event.get("evidence", {}).get("media_kind") == "video":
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


def send_summary(summary: dict[str, Any], notification: dict[str, Any]) -> dict[str, Any]:
    """Pilot uses a simulated transport; SMTP implementation remains configuration-driven."""
    mode = notification.get("mode", "simulated")
    if mode == "simulated":
        target = Path(notification["output_path"]); target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
        return {"mode": mode, "outcome": "simulated_sent", "path": str(target)}
    if mode != "smtp":
        return {"mode": mode, "outcome": "disabled"}
    credentials = Path(notification["credentials_path"])
    settings: dict[str, str] = {}
    for line in credentials.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1); settings[key.strip()] = value.strip()
    required = ("OPTIMUM_SMTP_HOST", "OPTIMUM_SMTP_PORT", "OPTIMUM_USERNAME", "OPTIMUM_PASSWORD")
    if any(not settings.get(key) for key in required):
        raise ValueError("SMTP credential configuration is incomplete")
    with smtplib.SMTP(settings["OPTIMUM_SMTP_HOST"], int(settings["OPTIMUM_SMTP_PORT"]), timeout=30) as smtp:
        smtp.starttls(); smtp.login(settings["OPTIMUM_USERNAME"], settings["OPTIMUM_PASSWORD"])
        smtp.sendmail(notification["from"], [notification["to"]], json.dumps(summary, indent=2))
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
    """Execute pilot only. Production is rejected before inspecting source or credentials."""
    authorization = config["authorization"]
    if authorization["mode"] == "production":
        raise ProductionExecutionDisabled("production execution is disabled pending separate authorization")
    transaction_id = str(uuid.uuid4())
    source_root, archive_root, video_root = config["source_root"], config["archive_root"], config["video_root"]
    plan = [record for record in plan_transfer(source_root, archive_root, config["archive_uuid"], transaction_id)
            if Path(record.get("source_path", "")).suffix.casefold() not in VIDEO_EXTENSIONS]
    for record in plan:
        record["media_kind"] = "image"
    plan.extend(plan_videos(source_root, video_root, transaction_id))
    plan_path = Path(config["plan_location"]).with_name(f"{Path(config['plan_location']).stem}.{transaction_id}.json")
    write_transfer_plan(plan_path, plan)
    _append_proposals(config["operations_log"], plan)
    simulate_deletion = bool(authorization.get("simulate_verified_source_deletion", False))
    events = execute_transfer_plan(plan, archive_root, config["synthetic_test_root"], config["operations_log"],
                                   retain_sources=not simulate_deletion, transaction_id=transaction_id,
                                   destination_roots=[archive_root, video_root], allow_videos=True)
    observations = run_face_tagging(events, transaction_id, config["tagging"], config["operations_log"])
    summary = {"transaction_id": transaction_id, "mode": authorization["mode"], "plan_path": str(plan_path),
               "events": events, "post_tag_observations": observations,
               "source_deletion": "simulated_verified_disposable_only" if simulate_deletion else "retained"}
    try:
        summary["notification"] = send_summary(summary, config["notification"])
    except Exception as exc:
        summary["notification"] = {"mode": config["notification"].get("mode"), "outcome": "failed", "reason": str(exc)}
    summary["notification_event"] = _notification_event(transaction_id, summary["notification"]["outcome"], summary["notification"])
    _append(config["operations_log"], summary["notification_event"])
    return summary
