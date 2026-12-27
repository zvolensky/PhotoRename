"""Optional integration proof for the existing tag_faces writer; uses only disposable files."""
import subprocess
import tempfile
import unittest
from pathlib import Path


TAG_PYTHON=Path(r"C:\Users\Thomas Zvolensky\anaconda3\envs\tag_faces\python.exe")
TAG_SCRIPT=Path(r"C:\Users\Thomas Zvolensky\Documents\Python Scripts\tag_faces\tag_faces1.py")


@unittest.skipUnless(TAG_PYTHON.is_file() and TAG_SCRIPT.is_file(), "established face-tagging environment is unavailable")
class DisposableFaceTaggingTests(unittest.TestCase):
    def test_real_tag_writer_changes_only_disposable_fixture_and_reports_hashes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);fixture=root/"fixture.jpg";script_copy=root/"tag_faces1.py"
            script_copy.write_bytes(TAG_SCRIPT.read_bytes())
            program='''
import hashlib, importlib.util, sys
from PIL import Image
import piexif
script, image=sys.argv[1:]
Image.new("RGB", (4,4), "red").save(image, "JPEG", exif=piexif.dump({"0th":{},"Exif":{},"GPS":{},"1st":{},"thumbnail":None}))
before=hashlib.sha256(open(image,"rb").read()).hexdigest()
spec=importlib.util.spec_from_file_location("tag_fixture", script); module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
module.write_tags(image, {"Synthetic Fixture"})
after=hashlib.sha256(open(image,"rb").read()).hexdigest()
print(before); print(after)
'''
            run=subprocess.run([str(TAG_PYTHON),"-c",program,str(script_copy),str(fixture)],capture_output=True,text=True,check=True,timeout=60)
            hashes=run.stdout.splitlines()
            self.assertEqual(len(hashes),2)
            self.assertNotEqual(hashes[0],hashes[1],"tagging must expose a separate post-processing hash")
            self.assertTrue(fixture.is_file())


if __name__=="__main__":
    unittest.main()
