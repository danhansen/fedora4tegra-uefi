import json
import os
from pathlib import Path
import subprocess
import sys

output = Path('/workspace/build-artifacts')
output.mkdir(exist_ok=True)
(output / 'builder-packages.lock').write_bytes(Path('/opt/jetson-builder/packages.lock').read_bytes())
(output / 'builder-snapshot.txt').write_bytes(Path('/opt/jetson-builder/snapshot').read_bytes())
os.execvp('python3', ['python3', './build-firmware.py'] + sys.argv[1:])
