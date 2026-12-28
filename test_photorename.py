import json
import tempfile
import unittest
from pathlib import Path
import PhotoRename
from PhotoRename import rename_files_in_folder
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
            rename_files_in_folder(year,config,dry_run=False,confirm=True,isolated_scope=True);self.assertFalse(early.exists());self.assertTrue((year/"2026-12-005-15.jpg").exists());self.assertTrue(canonical.exists());log=[json.loads(line) for line in (logs/"operations.jsonl").read_text().splitlines()];self.assertIn("planned",[event["outcome"] for event in log]);self.assertIn("started",[event["outcome"] for event in log]);self.assertIn("succeeded",[event["outcome"] for event in log])
    def test_finalized_names_are_never_resequenced_when_evidence_conflicts_or_is_unknown(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,_=self._config(root,archive);mismatch=year/"2026-07-016-15.jpg";unknown=year/"2026-01-001-UNK.jpg";mismatch.write_bytes(b"IMG_20260102_010203");unknown.write_bytes(b"plain")
            records=rename_files_in_folder(year,config);by_name={r["source_filename"]:r for r in records};self.assertEqual(by_name[mismatch.name]["action"],"preserve");self.assertEqual(by_name[unknown.name]["action"],"preserve");self.assertIn("canonical_filename_preserved",by_name[mismatch.name]["validation_results"])
    def test_gui_uses_one_folder_picker_auto_config_and_requires_confirmation(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,_=self._config(root,archive);item=year/"IMG_20261215_080000.jpg";item.write_bytes(b"image")
            with patch("PhotoRename.tk.Tk"),patch("PhotoRename.tk.Toplevel"),patch("PhotoRename.tk.Label"),patch("PhotoRename.tk.Button"),patch("PhotoRename._show_preview",return_value=False) as preview,patch("PhotoRename.filedialog.askopenfilenames",return_value=(str(item),)) as picker:
                PhotoRename._run_gui(str(config))
            self.assertEqual(picker.call_count,1);self.assertTrue(item.exists());self.assertTrue(preview.called)
    def test_gui_approval_and_stale_preview_are_guarded(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"archive";year=archive/"2026";year.mkdir(parents=True);config,_=self._config(root,archive);item=year/"IMG_20261215_080000.jpg";item.write_bytes(b"image")
            with patch("PhotoRename.tk.Tk"),patch("PhotoRename.tk.Toplevel"),patch("PhotoRename.tk.Label"),patch("PhotoRename.tk.Button"),patch("PhotoRename._show_preview",side_effect=[True,False]),patch("PhotoRename.filedialog.askopenfilenames",return_value=(str(item),)):
                PhotoRename._run_gui(str(config))
            self.assertFalse(item.exists());self.assertTrue((year/"2026-12-001-15.jpg").exists())
if __name__=="__main__":unittest.main()
