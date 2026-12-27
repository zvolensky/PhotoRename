import json
import sys
import tempfile
import unittest
from pathlib import Path

from photoarchive_daily_transfer import ProductionExecutionDisabled
from photoarchive_transfer_config import load_daily_config, plan_daily_transfer_config, run_daily_transfer_config
from photoarchive_transfer_execute import MARKER


class DailyTransferTests(unittest.TestCase):
    def _config(self, root: Path, *, delete: bool, notification_path: Path) -> tuple[dict, Path]:
        source=root/"source";archive=root/"archive";videos=root/"videos";external=root/"external"
        source.mkdir();archive.mkdir();videos.mkdir();external.mkdir()
        tagger=root/"fake_tag_faces.py"
        tagger.write_text("import sys\nfrom pathlib import Path\np=Path(sys.argv[1]); p.write_bytes(p.read_bytes()+b'TAG')\n",encoding="utf-8")
        config={"archive_uuid":"synthetic-archive","source_root":str(source),"archive_root":str(archive),"video_root":str(videos),"synthetic_test_root":str(root),"plan_location":str(external/"plan.json"),"operations_log":str(external/"operations.jsonl"),"authorization":{"mode":"pilot","allow_source_deletion":delete,"simulate_verified_source_deletion":delete},"tagging":{"python_executable":sys.executable,"script_path":str(tagger),"timeout_seconds":30},"notification":{"mode":"simulated","output_path":str(notification_path)}}
        path=root/"daily.json";path.write_text(json.dumps(config),encoding="utf-8")
        return config,path

    def test_disposable_rollover_videos_tagging_notification_and_simulated_deletion(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/MARKER).write_text("synthetic")
            config,path=self._config(root,delete=True,notification_path=root/"external"/"email.json")
            source=Path(config["source_root"])
            (source/"IMG_20261231_235959.jpg").write_bytes(b"image-december")
            (source/"IMG_20270101_000001.jpg").write_bytes(b"image-january")
            (source/"clip.mp4").write_bytes(b"video")
            summary=run_daily_transfer_config(path)
            self.assertFalse(any(source.iterdir()))
            self.assertTrue((Path(config["archive_root"])/"2026"/"2026-12-001-31.jpg").is_file())
            self.assertTrue((Path(config["archive_root"])/"2027"/"2027-01-001-01.jpg").is_file())
            self.assertEqual((Path(config["video_root"])/"clip.mp4").read_bytes(),b"video")
            self.assertEqual(len(summary["post_tag_observations"]),2)
            self.assertTrue(all(item["integrity_status"]=="changed" for item in summary["post_tag_observations"]))
            self.assertEqual(summary["notification"]["outcome"],"simulated_sent")
            self.assertEqual(summary["notification_event"]["transaction_id"],summary["transaction_id"])
            self.assertTrue(Path(summary["plan_path"]).is_file())
            events=[json.loads(line) for line in Path(config["operations_log"]).read_text().splitlines()]
            self.assertEqual({event["transaction_id"] for event in events},{summary["transaction_id"]})
            self.assertEqual(len([event for event in events if event["outcome"]=="succeeded"]),3)
            self.assertEqual(len([event for event in events if event["operation_type"]=="integrity_check"]),2)

    def test_notification_failure_is_reported_and_sources_remain_when_not_simulating_deletion(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/MARKER).write_text("synthetic")
            blocked=root/"blocked";blocked.write_text("file")
            config,path=self._config(root,delete=False,notification_path=blocked/"email.json")
            source=Path(config["source_root"]);item=source/"IMG_20261215_175527.jpg";item.write_bytes(b"image")
            summary=run_daily_transfer_config(path)
            self.assertTrue(item.exists())
            self.assertEqual(summary["notification"]["outcome"],"failed")
            self.assertEqual(summary["notification_event"]["outcome"],"failed")

    def test_production_configuration_is_explicit_but_disabled_before_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            config={"archive_uuid":"production-archive","source_root":"Z:\\source","archive_root":"Z:\\archive","video_root":"Z:\\videos","synthetic_test_root":"unused","plan_location":"Z:\\plans\\plan.json","operations_log":"Z:\\logs\\operations.jsonl","authorization":{"mode":"production","execution_enabled":False,"allow_source_deletion":False},"tagging":{"python_executable":"Z:\\tag.exe","script_path":"Z:\\tag.py"},"notification":{"mode":"smtp","credentials_path":"Z:\\secret.env","from":"x","to":"x"}}
            path=root/"production.json";path.write_text(json.dumps(config),encoding="utf-8")
            self.assertEqual(load_daily_config(path)["authorization"]["mode"],"production")
            with self.assertRaises(ProductionExecutionDisabled):run_daily_transfer_config(path)

    def test_bounded_production_execution_requires_verified_backup_and_uses_pre_tag_history_for_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"source";archive=root/"archive";videos=root/"videos";backup=root/"backup";logs=root/"logs"
            for folder in (source,archive,videos,backup,logs):folder.mkdir()
            tagger=root/"fake_tag_faces.py";tagger.write_text("import sys\nfrom pathlib import Path\np=Path(sys.argv[1]); p.write_bytes(p.read_bytes()+b'TAG')\n",encoding="utf-8")
            item=source/"IMG_20261215_175527.jpg";original=b"production-image";item.write_bytes(original)
            config={"archive_uuid":"production-archive","source_root":str(source),"archive_root":str(archive),"video_root":str(videos),"backup_root":str(backup),"synthetic_test_root":"unused","plan_location":str(logs/"plan.json"),"operations_log":str(logs/"operations.jsonl"),"production_approval_reference":"phase-4.4h-test","authorization":{"mode":"production","execution_enabled":True,"allow_source_deletion":True,"supervised_max_files":1,"allowed_source_relative_paths":[item.name]},"tagging":{"python_executable":sys.executable,"script_path":str(tagger)},"notification":{"mode":"simulated","output_path":str(logs/"email.json")}}
            path=root/"production.json";path.write_text(json.dumps(config),encoding="utf-8")
            summary=run_daily_transfer_config(path)
            self.assertFalse(item.exists())
            copied=archive/"2026"/"2026-12-001-15.jpg";self.assertTrue(copied.is_file())
            success=next(event for event in summary["events"] if event["outcome"]=="succeeded")
            backup_info=success["evidence"]["verified_backup"]
            self.assertEqual(Path(backup_info["path"]).read_bytes(),original)
            self.assertNotEqual(success["evidence"]["verified_transfer_hash_sha256"],summary["post_tag_observations"][0]["destination"]["sha256"])
            item.write_bytes(original)
            config["authorization"]["execution_enabled"]=False;path.write_text(json.dumps(config),encoding="utf-8")
            retry=plan_daily_transfer_config(path)["plan"][0]
            self.assertEqual(retry["duplicate_content"]["kind"],"sha256_exact_pre_tag_history")


if __name__=="__main__":
    unittest.main()
