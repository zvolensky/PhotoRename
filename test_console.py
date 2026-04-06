import os
import tempfile
import subprocess
import sys
import datetime

# Create temp dir with two files and identical getctime
import pathlib

tmpdir = tempfile.TemporaryDirectory()
folder = tmpdir.name
file1 = os.path.join(folder, 'other.jpg')
file2 = os.path.join(folder, '20230101_120000.jpg')
with open(file1, 'w') as f:
    f.write('a')
with open(file2, 'w') as f:
    f.write('b')

# Use python to run the script with --dry-run
python_exe = sys.executable
script = os.path.join(os.path.dirname(__file__), 'PhotoRename.py')

# Run with dry-run to avoid actual renames; no --console so it won't pause
proc = subprocess.run([python_exe, script, folder, '--dry-run'], capture_output=True, text=True)
print('STDOUT:\n', proc.stdout)
print('STDERR:\n', proc.stderr)

# Now run via the .bat so it passes --console and we can see the pause occurs; we won't actually wait for input,
# but the script prints the prompt; we run non-interactively and capture the output too.
bat = os.path.join(os.path.dirname(__file__), 'run_photorename.bat')
proc2 = subprocess.run([bat, folder, '--dry-run'], capture_output=True, text=True, shell=True)
print('BAT STDOUT:\n', proc2.stdout)
print('BAT STDERR:\n', proc2.stderr)

tmpdir.cleanup()
