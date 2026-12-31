import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from photoarchive_daily_transfer import ProductionExecutionDisabled, _apply_unattended_policy, _require_unattended_capacity, _trusted_transfer_hashes, build_current_integrity_observation, render_operational_summary, run_face_tagging, send_summary
from photoarchive_transfer_config import load_daily_config, plan_daily_transfer_config, run_daily_transfer_config
from photoarchive_transfer_execute import MARKER


class DailyTransferTests(unittest.TestCase):

    def test_smtp_summary_accepts_bom_and_plain_utf8_credentials_with_secure_meaningful_message(self):
        class FakeSMTP:
            instances = []

            def __init__(self, host, port, timeout):
                self.host, self.port, self.timeout = host, port, timeout
                self.started_tls = False
                self.login_values = None
                self.message = None
                self.__class__.instances.append(self)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def starttls(self):
                self.started_tls = True

            def login(self, username, password):
                self.login_values = (username, password)

            def send_message(self, message):
                self.message = message

        text = "OPTIMUM_SMTP_HOST=smtp.example.test\nOPTIMUM_SMTP_PORT=587\nOPTIMUM_USERNAME=fake-user\nOPTIMUM_PASSWORD=fake-password\n"
        with tempfile.TemporaryDirectory() as temp:
            for encoding in ("utf-8", "utf-8-sig"):
                with self.subTest(encoding=encoding):
                    credentials = Path(temp) / f"credentials-{encoding}.env"
                    credentials.write_text(text, encoding=encoding)
                    FakeSMTP.instances.clear()
                    with patch("photoarchive_daily_transfer.smtplib.SMTP", FakeSMTP):
                        outcome = send_summary(
                            {"transaction_id": "test-transaction", "events": [{"operation_type":"copy","outcome":"succeeded","correlation_id":"a","source":{"path":"missing"},"destination":{"path":"missing"},"evidence":{"media_kind":"image","verified_backup":None}}], "notification_test": True},
                            {"mode": "smtp", "credentials_path": str(credentials), "from": "sender@example.test", "to": "recipient@example.test"},
                        )
                    smtp = FakeSMTP.instances[0]
                    self.assertEqual(outcome, {"mode": "smtp", "outcome": "sent"})
                    self.assertEqual((smtp.host, smtp.port, smtp.timeout), ("smtp.example.test", 587, 30))
                    self.assertTrue(smtp.started_tls)
                    self.assertEqual(smtp.login_values, ("fake-user", "fake-password"))
                    self.assertEqual(smtp.message["Subject"], "PhotoArchiveCore Daily Media Transfer [OK] [TEST]")
                    plain=smtp.message.get_body(preferencelist=("plain",)).get_content(); html_part=smtp.message.get_body(preferencelist=("html",)).get_content()
                    self.assertIn("standalone SMTP transport test", plain)
                    self.assertNotIn("test-transaction", plain)
                    self.assertIn("PhotoArchiveCore Daily Media Transfer", html_part)
                    self.assertNotIn("test-transaction", html_part)
                    self.assertIn("standalone SMTP transport test", html_part)

    def test_operational_summary_is_concise_unique_and_status_precedence_is_correct(self):
        plan=[
            {"correlation_id":"image","source_relative_path":"phone/IMG_20261215_080000.jpg","proposed_filename":"2026-12-001-15.jpg","transfer_hash_sha256":"x","transfer_size_bytes":1,"validation_results":[]},
            {"correlation_id":"video","source_relative_path":"phone/VID_20261215_080100.mp4","proposed_filename":"VID_20261215_080100.mp4","transfer_hash_sha256":"x","transfer_size_bytes":1,"validation_results":[]},
            {"correlation_id":"dup","source_relative_path":"dup.jpg","duplicate_content":{"kind":"sha256_exact"},"validation_results":[]},
            {"correlation_id":"unknown","source_relative_path":"unknown.jpg","validation_results":["uncertain_date_requires_review"]},
            {"correlation_id":"collision","source_relative_path":"collision.jpg","collision_warnings":["destination collision"],"validation_results":[]},
            {"correlation_id":"failed","source_relative_path":"failed.jpg","proposed_filename":"2026-12-002-15.jpg","validation_results":[]},
        ]
        def event(correlation,outcome,kind="image",reason=None):
            return {"operation_type":"copy","outcome":outcome,"correlation_id":correlation,"source":{"path":str(Path("missing")/correlation)},"destination":{"path":str(Path("published")/correlation)},"evidence":{"media_kind":kind,"verified_backup":{"path":"backup"},"reason":reason}}
        summary={"transaction_id":"transaction","started_at_utc":"2026-12-28T04:00:00+00:00","finished_at_utc":"2026-12-28T04:01:02+00:00","source_deletion":"production_verified_backup_then_cleanup","plan_path":"plan.json","operations_log":"operations.jsonl","events":[event("image","started"),event("image","succeeded"),event("video","succeeded","video"),event("failed","failed",reason="source changed")],"post_tag_observations":[{"evidence":{"face_tagging":"completed"}}]}
        status,body=render_operational_summary(summary,plan)
        self.assertEqual(status,"ERRORS")
        self.assertIn("Pictures copied: 1; videos copied: 1",body)
        self.assertIn("Verified originals backed up: 2",body)
        self.assertIn("Deferred for review: 3", body)
        for label in ("Exact archive matches", "Capture date unavailable", "Filename conflict"):
            self.assertIn(label + " (1)", body)
        self.assertIn("phone/IMG_20261215_080000.jpg -> image",body)
        self.assertIn("phone/VID_20261215_080100.mp4 -> video",body)
        self.assertIn("failed.jpg",body); self.assertIn("Source changed",body)
        self.assertNotIn("\"correlation_id\"",body)

    def test_operational_summary_marks_review_and_no_media_without_raw_json(self):
        review_status,review=render_operational_summary({"transaction_id":"review","events":[],"post_tag_observations":[]},[{"correlation_id":"u","source_relative_path":"unknown.jpg","validation_results":["uncertain_date_requires_review"]}])
        empty_status,empty=render_operational_summary({"transaction_id":"empty","events":[],"post_tag_observations":[]},[])
        self.assertEqual(review_status,"REVIEW REQUIRED")
        self.assertIn("Capture date unavailable (1)",review)
        self.assertEqual(empty_status,"NO MEDIA")
        self.assertIn("Completed files:\n- none",empty)

    def test_operational_summary_explains_duplicate_matches_integrity_backup_and_next_action(self):
        plan=[
            {"correlation_id":"current","source_relative_path":"phone/IMG_current.jpg","duplicate_content":{"kind":"sha256_exact","matches":["2026-12-001-15.jpg","2026-12-002-15.jpg"]},"validation_results":[]},
            {"correlation_id":"historical","source_relative_path":"phone/IMG_historical.jpg","duplicate_content":{"kind":"sha256_exact_pre_tag_history","matches":["2026-12-003-15.jpg"]},"validation_results":[]},
            {"correlation_id":"date","source_relative_path":"phone/unknown.jpg","validation_results":["uncertain_date_requires_review"]},
        ]
        summary={"transaction_id":"tx","events":[],"post_tag_observations":[]}
        status,body=render_operational_summary(summary,plan)
        self.assertEqual(status,"REVIEW REQUIRED")
        self.assertIn("IMG_current.jpg -> 2026-12-001-15.jpg; 2026-12-002-15.jpg", body)
        self.assertIn("IMG_historical.jpg -> 2026-12-003-15.jpg", body)
        self.assertIn("Previously transferred (1)", body)
        self.assertIn("unknown.jpg", body)
        self.assertIn("Confirm the date in PhotoRename", body)
        self.assertIn("backups are verified", body)

    def test_grouped_exceptions_in_both_mail_parts(self):
        folder = r"C:\Archive\2026"
        plan = [{"source_relative_path": "chat/one&two.jpeg",
                 "validation_results": ["uncertain_date_requires_review"]}]
        for i in range(3):
            plan.append({"source_relative_path": f"phone/file{i}.jpg",
                         "duplicate_content": {"kind": "sha256_exact_pre_tag_history",
                                               "matches": [folder + rf"\image{i}.jpg"]}})
        summary = {"transaction_id": "hidden-id", "plan_path": "hidden.json",
                   "operations_log": "hidden.jsonl", "events": []}
        with tempfile.TemporaryDirectory() as temp, patch("photoarchive_daily_transfer.smtplib.SMTP") as smtp:
            credentials = Path(temp) / "smtp.env"
            credentials.write_text("OPTIMUM_SMTP_HOST=example.test\nOPTIMUM_SMTP_PORT=587\n"
                                   "OPTIMUM_USERNAME=user\nOPTIMUM_PASSWORD=dummy\n")
            send_summary(summary, {"mode": "smtp", "credentials_path": str(credentials),
                                   "from": "from@example.test", "to": "to@example.test"}, plan)
            message = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual(message.get_content_type(), "multipart/alternative")
        plain, markup = [part.get_content() for part in message.iter_parts()]
        for body in (plain, markup):
            for label in ("Exceptions (4)", "Capture date unavailable (1)", "Previously transferred (3)", folder):
                self.assertEqual(body.count(label), 1)
            self.assertEqual(body.count("Next step"), 2)
            for token in ("hidden", "integrity:", "uncertain_date_requires_review", "SHA-256"):
                self.assertNotIn(token, body)
            for i in range(3):
                self.assertEqual(body.count(f"file{i}.jpg"), 1)
                self.assertEqual(body.count(f"image{i}.jpg"), 1)
        self.assertIn("one&amp;two.jpeg", markup)
        self.assertNotIn("one&two.jpeg", markup)
        for i in range(3):
            self.assertIn(f"phone/file{i}.jpg -> image{i}.jpg", plain)
            self.assertRegex(markup, rf"phone/file{i}.jpg</td><td[^>]*>image{i}.jpg</td>")

    def test_candidate_and_scan_are_distinct_from_duplicates(self):
        plan = [{"source_filename": "a.jpg", "prior_rename_candidates": ["possible.jpg"],
                 "validation_results": ["prior_standalone_rename_candidate_requires_review"]},
                {"source_filename": "b.jpg", "validation_results": ["archive_duplicate_scan_incomplete_requires_review"]}]
        status, body = render_operational_summary({}, plan)
        self.assertEqual(status, "REVIEW REQUIRED")
        self.assertIn("a.jpg -> possible.jpg", body)
        self.assertIn("Archive search incomplete", body)
        self.assertNotIn("Exact archive matches", body)

    def test_duplicate_cleanup_is_not_face_tagged_and_is_not_counted_as_publication(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); image=root/"published.jpg"; image.write_bytes(b"published"); tagger=root/"tag.py"; tagger.write_text("from pathlib import Path; import sys; Path(sys.argv[1]).write_bytes(b'CHANGED')",encoding="utf-8")
            event={"outcome":"succeeded","operation_type":"copy","event_id":"e","correlation_id":"dup","source":{"path":str(root/"incoming.jpg")},"destination":{"path":str(image)},"evidence":{"media_kind":"image","verified_transfer_hash_sha256":"x","duplicate_cleanup":{"destination_path":str(image)}}}
            self.assertEqual(run_face_tagging([event],"tx",{"python_executable":sys.executable,"script_path":str(tagger)},str(root/"ops.jsonl")),[]); self.assertEqual(image.read_bytes(),b"published")
            status,body=render_operational_summary({"transaction_id":"tx","events":[event],"post_tag_observations":[]},[{"correlation_id":"dup","source_relative_path":"incoming.jpg","duplicate_content":{"kind":"sha256_exact","matches":["published.jpg"]},"validation_results":[]}])
            self.assertEqual(status,"OK"); self.assertIn("exact duplicates cleaned: 1",body); self.assertNotIn("Pictures copied: 1",body)

    def test_unattended_policy_approves_only_current_exact_duplicate_when_explicit(self):
        plan=[{"media_kind":"image","source_path":"source.jpg","destination_path":"archive.jpg","transfer_hash_sha256":"x","transfer_size_bytes":4,"duplicate_content":{"kind":"sha256_exact"},"collision_warnings":[],"validation_results":[]},{"media_kind":"image","source_path":"source2.jpg","destination_path":"archive2.jpg","transfer_hash_sha256":"x","transfer_size_bytes":4,"duplicate_content":{"kind":"sha256_exact_pre_tag_history"},"collision_warnings":[],"validation_results":[]}]
        _apply_unattended_policy(plan,True); self.assertTrue(plan[0]["execution_approved"]); self.assertFalse(plan[1]["execution_approved"])

    def test_current_integrity_observation_requires_approved_parent_and_exact_pixels(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); backup=root/"backup.png"; destination=root/"destination.png"
            from PIL import Image
            image=Image.new("RGB",(1,1),(10,20,30)); image.save(backup); image.save(destination)
            from photoarchive_core.hashes import sha256_file
            digest,size=sha256_file(backup); success={"operation_type":"copy","outcome":"succeeded","event_id":"event","transaction_id":"tx","correlation_id":"corr","source":{"size":size},"destination":{"path":str(destination)},"evidence":{"verified_transfer_hash_sha256":digest}}
            observation=build_current_integrity_observation(success,str(backup),"approval-1")
            self.assertTrue(observation["evidence"]["approved_current_integrity_observation"]); self.assertEqual(observation["parent_event_id"],"event"); self.assertEqual(observation["destination"]["sha256"],sha256_file(destination)[0])
            with self.assertRaises(ValueError): build_current_integrity_observation({**success,"evidence":{**success["evidence"],"duplicate_cleanup":{"kind":"current_byte_exact"}}},str(backup),"approval-1")

    def test_approved_current_observation_is_separately_gated(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); log=root/"ops.jsonl"; destination=root/"archive.jpg"; destination.write_bytes(b"x")
            success={"operation_type":"copy","outcome":"succeeded","event_id":"e","transaction_id":"tx","correlation_id":"c","source":{"path":"source","sha256":"hash","size":1},"destination":{"path":str(destination)},"evidence":{"verified_transfer_hash_sha256":"hash","verified_backup":{"path":"backup"}}}
            observation={"operation_type":"integrity_check","outcome":"observed","event_id":"i","parent_event_id":"e","correlation_id":"c","destination":{"path":str(destination)},"evidence":{"approved_current_integrity_observation":True,"original_success_event_id":"e","original_backup_sha256":"hash","original_backup_size":1,"postprocessing_hash_sha256":"current"}}
            log.write_text(__import__("json").dumps(success)+"\n"+__import__("json").dumps(observation)+"\n",encoding="utf-8")
            self.assertIsNone(_trusted_transfer_hashes(str(root),str(root),False)["hash"][0]["post_tag_hash_sha256"]); self.assertEqual(_trusted_transfer_hashes(str(root),str(root),True)["hash"][0]["post_tag_hash_sha256"],"current")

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

    def test_unattended_production_requires_distinct_authorization_and_defers_unsafe_records(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/"source";archive=root/"archive";videos=root/"videos";backup=root/"backup";logs=root/"logs"
            for folder in (source,archive,videos,backup,logs):folder.mkdir()
            tagger=root/"fake_tag_faces.py";tagger.write_text("import sys\nfrom pathlib import Path\np=Path(sys.argv[1]); p.write_bytes(p.read_bytes()+b'TAG')\n",encoding="utf-8")
            originals={"IMG_20261231_235959.jpg":b"december","IMG_20270101_000001.jpg":b"january","IMG_20270101_000002.jpg":b"third","clip.mp4":b"video"}
            for name,data in originals.items():(source/name).write_bytes(data)
            (source/"zduplicate.jpg").write_bytes(originals["IMG_20261231_235959.jpg"])
            (source/"unknown.jpg").write_bytes(b"unknown")
            quick=source/"Quick Share";quick.mkdir();(quick/"shared.mp4").write_bytes(b"quick-share")
            config={"archive_uuid":"production-archive","source_root":str(source),"archive_root":str(archive),"video_root":str(videos),"backup_root":str(backup),"synthetic_test_root":"unused","plan_location":str(logs/"plan.json"),"operations_log":str(logs/"operations.jsonl"),"production_approval_reference":"phase-4.4i-test","authorization":{"mode":"unattended_production","execution_enabled":True,"allow_source_deletion":True,"unattended_enabled":True,"unattended_approval_reference":"phase-4.4i-disposable-test","minimum_free_bytes":1048576},"tagging":{"python_executable":sys.executable,"script_path":str(tagger)},"notification":{"mode":"simulated","output_path":str(logs/"email.json")}}
            path=root/"unattended.json";path.write_text(json.dumps(config),encoding="utf-8")
            summary=run_daily_transfer_config(path)
            self.assertEqual(len([event for event in summary["events"] if event["outcome"]=="succeeded"]),4)
            self.assertFalse(any((source/name).exists() for name in originals))
            self.assertTrue((source/"zduplicate.jpg").exists())
            self.assertTrue((source/"unknown.jpg").exists())
            self.assertTrue((quick/"shared.mp4").exists())
            self.assertTrue((archive/"2026"/"2026-12-001-31.jpg").is_file())
            self.assertTrue((archive/"2027"/"2027-01-001-01.jpg").is_file())
            self.assertTrue((videos/"clip.mp4").is_file())
            success=[event for event in summary["events"] if event["outcome"]=="succeeded"]
            self.assertTrue(all(event["evidence"]["verified_backup"] for event in success))
            self.assertEqual(summary["notification"]["outcome"],"simulated_sent")
            config["authorization"]["unattended_enabled"]=False;path.write_text(json.dumps(config),encoding="utf-8")
            with self.assertRaises(ValueError):load_daily_config(path)

    def test_unattended_rejects_supervised_allowlist_and_insufficient_reserve(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in ("source","archive","videos","backup","logs"):(root/name).mkdir()
            config={"archive_uuid":"production-archive","source_root":str(root/"source"),"archive_root":str(root/"archive"),"video_root":str(root/"videos"),"backup_root":str(root/"backup"),"synthetic_test_root":"unused","plan_location":str(root/"logs"/"plan.json"),"operations_log":str(root/"logs"/"operations.jsonl"),"production_approval_reference":"phase-4.4i-test","authorization":{"mode":"unattended_production","execution_enabled":True,"allow_source_deletion":True,"unattended_enabled":True,"unattended_approval_reference":"phase-4.4i-test","minimum_free_bytes":1048576,"allowed_source_relative_paths":["not-allowed.jpg"]},"tagging":{},"notification":{"mode":"simulated","output_path":str(root/"logs"/"email.json")}}
            path=root/"unattended.json";path.write_text(json.dumps(config),encoding="utf-8")
            with self.assertRaises(ValueError):load_daily_config(path)
            config["authorization"].pop("allowed_source_relative_paths")
            config["authorization"]["minimum_free_bytes"]=0;path.write_text(json.dumps(config),encoding="utf-8")
            with self.assertRaises(ValueError):load_daily_config(path)

    def test_unattended_capacity_fails_before_publication_when_storage_or_log_is_unavailable(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in ("archive","backup","logs"):(root/name).mkdir()
            config={"archive_root":str(root/"archive"),"backup_root":str(root/"backup"),"operations_log":str(root/"logs"/"operations.jsonl"),"authorization":{"minimum_free_bytes":1048576}}
            plan=[{"execution_approved":True,"transfer_size_bytes":10}]
            with patch("photoarchive_daily_transfer.shutil.disk_usage", side_effect=OSError("unavailable")):
                with self.assertRaises(RuntimeError):_require_unattended_capacity(plan,config)
            with patch("photoarchive_daily_transfer._prepare_log", side_effect=OSError("unavailable")):
                with self.assertRaises(RuntimeError):_require_unattended_capacity(plan,config)


if __name__=="__main__":
    unittest.main()
