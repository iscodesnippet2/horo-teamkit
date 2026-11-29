import subprocess
import sys
import tempfile
from pathlib import Path

import garage

LOG = "IN AA 2026-02-02 10:00\nOUT AA 2026-02-02 11:00\nIN BB 2026-02-03 20:00\nLOST BB 2026-02-03 21:00\n"

with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "2026-02.json"
    sig = garage.export_signed(garage.parse_log(LOG), "2026-02", str(out))
    check = subprocess.run(["garage-signer", "verify", str(out), sig], capture_output=True, text=True)
    if check.returncode != 0:
        sys.exit(f"acceptance failed: {check.stdout}{check.stderr}")
print("acceptance ok")
