import json
import shutil
import tempfile
import unittest
from pathlib import Path
import PhotoRename
from PhotoRename import rename_files_in_folder
from photoarchive_standalone import parse_manual_date, plan_standalone, execute_standalone
from unittest.mock import patch

class TestPhotoRename(unittest.TestCase):
    def _config(self,root,archive):
        logs=root/"logs";logs.mkdir();path=root/"archive.json";path.write_text(json.dumps({"archive_uuid":"standalone-test","archive_root":str(archive),"operations_log":str(logs/"operations.jsonl")}),encoding="utf-8");return path,logs
    def test_requires_explicit_context_and_never_uses_ctime(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);folder=root/"stage";folder.mkdir();item=folder/"IMG_20261215_080000.jpg";item.write_bytes(b"image")
            records=rename_files_in_folder(folder);self.assertTrue(item.exists());self.assertIn("explicit archive configuration",records[0]["validation_results"][0])
    def test_staging_folder_is_preview_deferred_and_non_images_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";archive.mkdir();(archive/"2026").mkdir();stage=root/"stage";stage.mkdir();image=stage/"IMG_20261215_080000.jpg";video=stage/"clip.mp4";image.write_bytes(b"image");video.write_bytes(b"video");config,_=self._config(root,archive)
            records=rename_files_in_folder(stage,config,dry_run=False,confirm=True);self.assertTrue(image.exists());self.assertTrue(video.exists());self.assertIn("outside_configured_isolated_annual_archive_scope",next(x for x in records if x["source_filename"]==image.name)["validation_results"]);self.assertIn("non_image_or_video_unchanged",next(x for x in records if x["source_filename"]==video.name)["validation_results"])
    def test_confirmed_isolated_archive_rename_logs_and_preserves_canonical(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,logs=self._config(root,archive);canonical=year/"2026-12-004-01.jpg";canonical.write_bytes(b"old");early=year/"IMG_20261215_080000.jpg";early.write_bytes(b"early")
            preview=rename_files_in_folder(year,config,dry_run=True);self.assertTrue(early.exists());self.assertEqual(next(x for x in preview if x["source_filename"]==early.name)["proposed_filename"],"2026-12-005-15.jpg")
            with patch("photoarchive_standalone.os.link",side_effect=lambda source,destination: shutil.copy2(source,destination)):
                rename_files_in_folder(year,config,dry_run=False,confirm=True,isolated_scope=True)
            self.assertFalse(early.exists());self.assertTrue((year/"2026-12-005-15.jpg").exists());self.assertTrue(canonical.exists());log=[json.loads(line) for line in (logs/"operations.jsonl").read_text().splitlines()];self.assertIn("planned",[event["outcome"] for event in log]);self.assertIn("started",[event["outcome"] for event in log]);self.assertIn("succeeded",[event["outcome"] for event in log])
    def test_finalized_names_are_never_resequenced_when_evidence_conflicts_or_is_unknown(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,_=self._config(root,archive);mismatch=year/"2026-07-016-15.jpg";unknown=year/"2026-01-001-UNK.jpg";mismatch.write_bytes(b"IMG_20260102_010203");unknown.write_bytes(b"plain")
            records=rename_files_in_folder(year,config);by_name={r["source_filename"]:r for r in records};self.assertEqual(by_name[mismatch.name]["action"],"preserve");self.assertEqual(by_name[unknown.name]["action"],"preserve");self.assertIn("canonical_filename_preserved",by_name[mismatch.name]["validation_results"])
    def test_gui_uses_one_folder_picker_auto_config_and_requires_confirmation(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,_=self._config(root,archive);item=year/"IMG_20261215_080000.jpg";item.write_bytes(b"image")
            with patch("PhotoRename.tk.Tk"),patch("PhotoRename.tk.Toplevel"),patch("PhotoRename.tk.Label"),patch("PhotoRename.tk.Button"),patch("PhotoRename._show_preview",return_value=(False,{})) as preview,patch("PhotoRename.filedialog.askopenfilenames",return_value=(str(item),)) as picker:
                PhotoRename._run_gui(str(config))
            self.assertEqual(picker.call_count,1);self.assertTrue(item.exists());self.assertTrue(preview.called)
    def test_gui_approval_and_stale_preview_are_guarded(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,_=self._config(root,archive);item=year/"IMG_20261215_080000.jpg";item.write_bytes(b"image")
            with patch("PhotoRename.tk.Tk"),patch("PhotoRename.tk.Toplevel"),patch("PhotoRename.tk.Label"),patch("PhotoRename.tk.Button"),patch("PhotoRename._show_preview",side_effect=[(True,{}),(False,{})]),patch("PhotoRename.filedialog.askopenfilenames",return_value=(str(item),)),patch("photoarchive_standalone.os.link",side_effect=lambda source,destination: shutil.copy2(source,destination)):
                PhotoRename._run_gui(str(config))
            self.assertFalse(item.exists());self.assertTrue((year/"2026-12-001-15.jpg").exists())

    def test_manual_date_parser_validates_exact_partial_and_leap_dates(self):
        self.assertEqual(parse_manual_date("2026-02", 2026).day, None)
        self.assertEqual(parse_manual_date("2026-02-28", 2026).day, 28)
        self.assertEqual(parse_manual_date("2024-02-29", 2024).day, 29)
        for value, year in (("2026-02-29", 2026), ("2026-04-31", 2026), ("2025-02-29", 2025), ("2025-02-01", 2026)):
            with self.assertRaises(ValueError): parse_manual_date(value, year)

    def test_manual_date_flows_into_proposal_and_append_only_event(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,logs=self._config(root,archive)
            item=year/"social-export.jpg";item.write_bytes(b"social")
            records=plan_standalone(str(year),str(config),selected_paths=[str(item)],manual_dates={str(item):"2026-02-03"})
            record=records[0];self.assertEqual(record["action"],"rename");self.assertEqual(record["proposed_filename"],"2026-02-001-03.jpg");self.assertEqual(record["capture_evidence"]["manual_assignment"]["provenance"],"manual_assignment")
            with patch("photoarchive_standalone.os.link",side_effect=lambda source,destination: shutil.copy2(source,destination)):
                execute_standalone(str(year),str(config),confirm=True,isolated_scope=True,selected_paths=[str(item)],manual_dates={str(item):"2026-02-03"},expected={record["source_path"]:record["destination_path"]})
            events=[json.loads(line) for line in (logs/"operations.jsonl").read_text().splitlines() if line.strip()]
            success=next(event for event in events if event["outcome"]=="succeeded");self.assertEqual(success["evidence"]["capture_evidence"]["manual_assignment"]["provenance"],"manual_assignment")

    def test_manual_partial_date_proposes_unknown_day_and_invalid_input_defers(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,_=self._config(root,archive);item=year/"social.jpg";item.write_bytes(b"social")
            partial=plan_standalone(str(year),str(config),selected_paths=[str(item)],manual_dates={str(item):"2026-02"})[0]
            self.assertEqual(partial["action"],"rename");self.assertEqual(partial["proposed_filename"],"2026-02-001-UNK.jpg")
            invalid=plan_standalone(str(year),str(config),selected_paths=[str(item)],manual_dates={str(item):"2026-02-29"})[0]
            self.assertEqual(invalid["action"],"defer");self.assertTrue(any("valid calendar date" in value for value in invalid["validation_results"]))

    def test_results_state_distinguishes_success_failure_and_stale_preview(self):
        self.assertEqual(PhotoRename._result_state({"action":"renamed"})[0],"Renamed")
        self.assertEqual(PhotoRename._result_state({"action":"rename","validation_results":["rename_failed: destination unavailable"]})[0],"Failed")
        self.assertEqual(PhotoRename._result_state({"action":"rename","validation_results":["preview_changed_requires_new_confirmation"]})[0],"Stale preview")
        self.assertEqual(PhotoRename._result_state({"action":"preserve"})[0],"Preserved")

    def test_duplicate_evidence_keeps_all_archive_matches_and_labels_exact_duplicate(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,_=self._config(root,archive)
            payload=b"same bytes"; (year/"2026-12-001-UNK.jpg").write_bytes(payload); (year/"2026-12-002-15.jpg").write_bytes(payload); incoming=year/"IMG_20261215_080000.jpg"; incoming.write_bytes(payload)
            record=plan_standalone(str(year),str(config),selected_paths=[str(incoming)])[0]
            self.assertEqual(record["action"],"defer"); self.assertEqual(record["duplicate_evidence"]["kind"],"archive"); self.assertEqual(len(record["duplicate_evidence"]["matches"]),2); self.assertIn("identical file bytes",PhotoRename._result_state(record)[1])

    def test_selected_batch_duplicates_are_all_deferred_but_distinct_burst_bytes_are_not(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,_=self._config(root,archive)
            first=year/"IMG_20261215_080000.jpg"; second=year/"IMG_20261215_080001.jpg"; first.write_bytes(b"burst-a"); second.write_bytes(b"burst-a")
            records=plan_standalone(str(year),str(config),selected_paths=[str(first),str(second)]); self.assertTrue(all(r["action"]=="defer" for r in records)); self.assertTrue(all(r["duplicate_evidence"]["kind"]=="incoming_batch" for r in records)); self.assertEqual(records[0]["duplicate_evidence"]["matches"],[first.name,second.name])
            second.write_bytes(b"burst-b"); distinct=plan_standalone(str(year),str(config),selected_paths=[str(first),str(second)]); self.assertTrue(all(r["action"]=="rename" for r in distinct)); self.assertNotEqual(distinct[0]["transfer_hash_sha256"],distinct[1]["transfer_hash_sha256"])
if __name__=="__main__":unittest.main()
