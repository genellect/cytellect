"""Check that the prepared public inputs are the recorded ones, byte for byte (CI browser-e2e, dev.py public-inputs)."""
import hashlib
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
recorded = {entry["sha256"] for entry in
            json.loads((root / "fixtures/public/workspace-inputs.json").read_text(encoding="utf-8"))["files"]}
prepared = [path for path in sorted(Path(sys.argv[1]).iterdir()) if path.suffix.lower() in {".tif", ".tiff"}]
changed = [path.name for path in prepared if hashlib.sha256(path.read_bytes()).hexdigest() not in recorded]
if not prepared or changed:
    sys.exit(f"Not what fixtures/public/workspace-inputs.json records: {changed or 'none prepared'}")
print(f"{len(prepared)} prepared inputs match fixtures/public/workspace-inputs.json")
