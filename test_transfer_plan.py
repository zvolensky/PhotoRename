import struct
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from photoarchive_transfer_plan import _historical_pixel_proof, extract_capture_evidence, plan_transfer


def jpeg_with_datetime(value="2025:12:31 23:59:58"):
    raw = value.encode("ascii") + b"\0"
    tiff = struct.pack("<2sHIH", b"II", 42, 8, 1)
    tiff += struct.pack("<HHII", 0x9003, 2, len(raw), 26) + struct.pack("<I", 0) + raw
    return b"\xff\xd8" + b"Exif\x00\x00" + tiff


class TransferPlanTests(unittest.TestCase):
    def _folder(self, root, year):
        path = Path(root) / str(year); path.mkdir(parents=True, exist_ok=True); return path

    def test_year_boundary_metadata_and_camera_filename_plan(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = root / "source"; archive = root / "archive"; source.mkdir()
            (source / "phone.jpg").write_bytes(jpeg_with_datetime())
            (source / "IMG_20260101_010203.jpg").write_bytes(b"camera")
            (self._folder(archive, 2025) / "2025-12-002-UNK.jpg").write_bytes(b"existing")
            self._folder(archive, 2026)
            plan = plan_transfer(str(source), str(archive), "synthetic-archive")
            by_name = {item["source_filename"]: item for item in plan}
            self.assertEqual(by_name["phone.jpg"]["destination_year"], 2025)
            self.assertEqual(by_name["phone.jpg"]["proposed_filename"], "2025-12-003-31.jpg")
            self.assertEqual(by_name["IMG_20260101_010203.jpg"]["destination_year"], 2026)
            self.assertEqual(by_name["IMG_20260101_010203.jpg"]["proposed_filename"], "2026-01-001-01.jpg")
            self.assertEqual(by_name["IMG_20260101_010203.jpg"]["capture_evidence"]["recognized_filename"]["capture_time"], "01:02:03")
            self.assertEqual(by_name["phone.jpg"]["operation_event"]["outcome"], "planned")
            self.assertIsNone(by_name["phone.jpg"]["postprocessing_hash_sha256"])
            self.assertEqual((source / "phone.jpg").read_bytes(), jpeg_with_datetime())

    def test_run_and_file_correlation_ids_link_proposals(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"source";archive=root/"archive";source.mkdir();archive.mkdir()
            transaction_id="00000000-0000-0000-0000-000000000321"; (source/"IMG_20260101_010203.jpg").write_bytes(b"camera")
            record=plan_transfer(str(source),str(archive),"synthetic-archive",transaction_id)[0]
            self.assertEqual(record["transaction_id"],transaction_id)
            self.assertEqual(record["operation_event"]["transaction_id"],transaction_id)
            self.assertEqual(record["operation_event"]["correlation_id"],record["correlation_id"])
            self.assertEqual(record["operation_event"]["evidence"]["correlation_id"],record["correlation_id"])

    def test_recursive_quick_share_batch_duplicate_and_nested_collision(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/"source"; archive=root/"archive"; source.mkdir(); (source/"nested").mkdir(); (source/"Quick Share").mkdir(); self._folder(archive,2025)
            (source/"nested"/"20250102.jpg").write_bytes(b"same"); (source/"20250103.jpg").write_bytes(b"same"); (source/"Quick Share"/"20250104.jpg").write_bytes(b"skip")
            nested=self._folder(archive,2025)/"nested"; nested.mkdir(); (nested/"2025-01-001-02.jpg").write_bytes(b"existing")
            plan=plan_transfer(str(source),str(archive),"synthetic-archive"); by_name={item["source_relative_path"]:item for item in plan}
            self.assertIn("quick_share_excluded",by_name["Quick Share\\20250104.jpg"]["validation_results"])
            self.assertIn("sha256_exact_incoming_batch",[item["duplicate_content"]["kind"] for item in by_name.values() if item["duplicate_content"]])
            self.assertEqual(by_name["nested\\20250102.jpg"]["proposed_filename"],None)
            self.assertEqual(by_name["20250103.jpg"]["proposed_filename"],None)
            self.assertEqual(set(by_name["nested\\20250102.jpg"]["duplicate_content"]["matches"]),{"nested\\20250102.jpg","20250103.jpg"})

    def test_uncertain_duplicate_missing_inventory_and_video_require_review(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = root / "source"; archive = root / "archive"; source.mkdir(); archive.mkdir()
            (source / "unknown.jpg").write_bytes(b"unknown")
            (source / "20250102.jpg").write_bytes(b"duplicate")
            (source / "movie.mp4").write_bytes(b"video")
            destination = self._folder(archive, 2025); (destination / "old.jpg").write_bytes(b"duplicate")
            plan = plan_transfer(str(source), str(archive), "synthetic-archive")
            by_name = {item["source_filename"]: item for item in plan}
            self.assertIn("uncertain_date_requires_review", by_name["unknown.jpg"]["validation_results"])
            self.assertEqual(by_name["20250102.jpg"]["duplicate_content"]["kind"], "sha256_exact")
            self.assertIn("video_handling_remains_existing_transfer_workflow", by_name["movie.mp4"]["validation_results"])
            (source / "20260102.jpg").write_bytes(b"new")
            missing = {item["source_filename"]: item for item in plan_transfer(str(source), str(archive), "synthetic-archive")}["20260102.jpg"]
            self.assertIn("new_annual_destination_folder", missing["validation_results"])

    def test_unknown_date_exact_archive_match_is_reported_before_date_review(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/"source"; archive=root/"archive"; source.mkdir(); destination=self._folder(archive,2025)
            (source/"unknown.jpg").write_bytes(b"identical"); (destination/"2025-12-001-UNK.jpg").write_bytes(b"identical")
            record=next(item for item in plan_transfer(str(source),str(archive),"synthetic-archive") if item["source_filename"]=="unknown.jpg")
            self.assertEqual(record["duplicate_content"]["kind"],"sha256_exact"); self.assertIn("2025\\2025-12-001-UNK.jpg",record["duplicate_content"]["matches"])

    def test_unknown_source_with_prior_standalone_rename_candidate_is_deferred(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/"source"; archive=root/"archive"; source.mkdir(); self._folder(archive,2026); item=source/"Messenger_unknown.jpeg"; item.write_bytes(b"new")
            record=next(x for x in plan_transfer(str(source),str(archive),"synthetic-archive",prior_rename_candidates={item.name:[str(archive/"2026"/"2026-12-047-23.jpeg")]}) if x["source_filename"]==item.name)
            self.assertIn("prior_standalone_rename_candidate_requires_review",record["validation_results"]); self.assertIn("2026-12-047-23.jpeg",record["prior_rename_candidates"][0])

    def test_duplicate_scan_is_complete_without_limit_and_explicitly_incomplete_with_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/"source"; archive=root/"archive"; source.mkdir(); self._folder(archive,2026); (source/"unknown.jpg").write_bytes(b"unknown")
            (archive/"2026"/"other.jpg").write_bytes(b"other"); complete=next(x for x in plan_transfer(str(source),str(archive),"synthetic-archive") if x["source_filename"]=="unknown.jpg"); self.assertNotIn("archive_duplicate_scan_incomplete_requires_review",complete["validation_results"])
            incomplete=next(x for x in plan_transfer(str(source),str(archive),"synthetic-archive",duplicate_scan_limit=0) if x["source_filename"]=="unknown.jpg"); self.assertIn("archive_duplicate_scan_incomplete_requires_review",incomplete["validation_results"])

    def test_creation_date_fallback_is_opt_in_estimated_and_lower_priority(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/"source"; archive=root/"archive"; source.mkdir(); self._folder(archive,2026); item=source/"social-export.jpg"; item.write_bytes(b"photo")
            with patch("photoarchive_transfer_plan._windows_creation_datetime",return_value=__import__("datetime").datetime(2026,12,29,23,59)):
                normal=next(x for x in plan_transfer(str(source),str(archive),"synthetic-archive") if x["source_filename"]==item.name)
                estimated=next(x for x in plan_transfer(str(source),str(archive),"synthetic-archive",allow_creation_fallback=True) if x["source_filename"]==item.name)
            self.assertIn("uncertain_date_requires_review",normal["validation_results"]); self.assertEqual(estimated["capture_evidence"]["creation_date_fallback"]["estimated"],True); self.assertEqual(estimated["capture_evidence"]["creation_date_fallback"]["capture_date_claim"],False); self.assertEqual(estimated["destination_year"],2026); self.assertEqual(estimated["operation_event"]["evidence"]["estimated_date"],True); self.assertIn("creation_date_fallback",estimated["operation_event"]["evidence"]["capture_evidence"])
            malformed=source/"IMG_20261340_250000.jpg"; malformed.write_bytes(b"bad")
            with patch("photoarchive_transfer_plan._windows_creation_datetime",return_value=__import__("datetime").datetime(2026,12,29,23,59)):
                malformed_record=next(x for x in plan_transfer(str(source),str(archive),"synthetic-archive",allow_creation_fallback=True) if x["source_filename"]==malformed.name)
            self.assertIsNone(malformed_record["capture_evidence"].get("creation_date_fallback")); self.assertIn("malformed recognized filename date",malformed_record["capture_evidence"]["conflicts"])

    def test_historical_pixel_proof_accepts_metadata_only_change_and_rejects_pixel_change(self):
        from PIL import Image, PngImagePlugin
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/"source.png"; backup=root/"backup.png"; destination=root/"destination.png"
            pixels=[(10,20,30),(40,50,60)]; image=Image.new("RGB",(2,1)); image.putdata(pixels); image.save(source); image.save(backup)
            altered=Image.new("RGB",(2,1)); altered.putdata(pixels); info=PngImagePlugin.PngInfo(); info.add_text("note","tagged"); altered.save(destination,pnginfo=info)
            from photoarchive_core import hashes
            from photoarchive_core.hashes import sha256_file
            digest,size=sha256_file(source); history={"source_hash_sha256":digest,"source_size_bytes":size,"backup_path":str(backup),"destination_path":str(destination),"post_tag_hash_sha256":None,"prior_operation_type":"copy","prior_outcome":"succeeded","prior_event_id":"event","prior_transaction_id":"tx","prior_correlation_id":"corr"}
            self.assertTrue(_historical_pixel_proof(source,history,hashes))
            altered.putpixel((0,0),(99,99,99)); altered.save(destination,pnginfo=info); self.assertFalse(_historical_pixel_proof(source,history,hashes))
            self.assertFalse(_historical_pixel_proof(source,{**history,"backup_path":None},hashes)); self.assertFalse(_historical_pixel_proof(source,{**history,"destination_path":str(root/"missing.png")},hashes))

    def test_historical_pixel_proof_rejects_palette_and_multiframe_formats(self):
        from PIL import Image
        from photoarchive_core import hashes
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=root/"source.png"; backup=root/"backup.png"; destination=root/"destination.png"; image=Image.new("P",(1,1)); image.putpixel((0,0),1); image.save(source); image.save(backup); image.save(destination)
            digest,size=hashes.sha256_file(source); history={"source_hash_sha256":digest,"source_size_bytes":size,"backup_path":str(backup),"destination_path":str(destination),"prior_operation_type":"copy","prior_outcome":"succeeded","prior_event_id":"e","prior_transaction_id":"t","prior_correlation_id":"c"}
            self.assertFalse(_historical_pixel_proof(source,history,hashes))

    def test_capture_evidence_does_not_treat_filesystem_time_as_capture(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "photo.jpg"; path.write_bytes(jpeg_with_datetime("2024:02:29 12:00:00"))
            from photoarchive_core import filenames
            evidence = extract_capture_evidence(path, filenames)
            self.assertEqual(evidence["capture_metadata"]["year"], 2024)
            self.assertFalse(evidence["filesystem_creation_time_is_capture_evidence"])

    def test_monthly_sequences_follow_capture_chronology_not_source_path(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"source";archive=root/"archive";source.mkdir();archive.mkdir()
            self._folder(archive,2026).joinpath("2026-12-005-01.jpg").write_bytes(b"existing")
            (source/"z-last-name.jpg").write_bytes(b"late")
            (source/"IMG_20261226_120000.jpg").write_bytes(b"dec26")
            (source/"a-first-name.jpg").write_bytes(b"first")
            (source/"IMG_20261215_235959.jpg").write_bytes(b"dec15-late")
            (source/"IMG_20261215_080000.jpg").write_bytes(b"dec15-early")
            (source/"IMG_20261215_080001.jpg").write_bytes(b"dec15-early")
            (source/"IMG_20270101_000001.jpg").write_bytes(b"new-year")
            (source/"unknown.jpg").write_bytes(b"unknown")
            plan=plan_transfer(str(source),str(archive),"synthetic-archive")
            by_name={item["source_filename"]:item for item in plan}
            self.assertEqual(by_name["IMG_20261215_080000.jpg"]["proposed_filename"],None)
            self.assertEqual(by_name["IMG_20261215_235959.jpg"]["proposed_filename"],"2026-12-006-15.jpg")
            self.assertEqual(by_name["IMG_20261226_120000.jpg"]["proposed_filename"],"2026-12-007-26.jpg")
            self.assertEqual(by_name["IMG_20270101_000001.jpg"]["proposed_filename"],"2027-01-001-01.jpg")
            self.assertEqual(by_name["IMG_20261215_080001.jpg"]["duplicate_content"]["kind"],"sha256_exact_incoming_batch")
            self.assertEqual(by_name["IMG_20261215_080000.jpg"]["duplicate_content"]["kind"],"sha256_exact_incoming_batch")
            self.assertIsNone(by_name["unknown.jpg"]["proposed_filename"])


if __name__ == "__main__": unittest.main()
