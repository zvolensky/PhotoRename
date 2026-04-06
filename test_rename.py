import os
import datetime
import tempfile
from PhotoRename import rename_files_in_folder

# Create a temporary directory for the test
with tempfile.TemporaryDirectory() as tmpdir:
    # We'll monkeypatch os.path.getctime so both files get the same creation timestamp.
    fixed_dt = datetime.datetime(2023, 1, 1, 12, 0, 0)
    fixed_ts = fixed_dt.timestamp()

    original_getctime = os.path.getctime
    os.path.getctime = lambda path: fixed_ts

    try:
        # Create a file that is *already* in the desired format
        already_name = fixed_dt.strftime("%Y%m%d_%H%M%S") + ".jpg"
        already_path = os.path.join(tmpdir, already_name)
        with open(already_path, "w") as f:
            f.write("this file already has the right name\n")

        # Create another file that does not match the format
        other_path = os.path.join(tmpdir, "other.jpg")
        with open(other_path, "w") as f:
            f.write("just another photo\n")

        # Run renamer
        print("Before:")
        print(os.listdir(tmpdir))
        rename_files_in_folder(tmpdir)
        print("After:")
        print(os.listdir(tmpdir))
    finally:
        # restore function
        os.path.getctime = original_getctime
