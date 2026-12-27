"""Processes the 34 extra samples with the real AI and checks every result.

    python scripts/check_extra.py

Uses a temporary database, so your saved history and the live site aren't touched.
Uses about 33 free Gemini requests.
"""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(tempfile.mkdtemp()) / 'check.db').as_posix()}"

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from backend import pipeline, store  # noqa: E402
from extra_samples import EXTRA  # noqa: E402


def process(spec: dict) -> dict:
    data = (ROOT / "samples" / spec["file"]).read_bytes()
    run_id = store.create_run(Path(spec["file"]).name, data)
    for _ in pipeline.process(run_id, spec["file"], data):
        pass
    return store.get_run(run_id)


if __name__ == "__main__":
    store.setup()
    failures = 0
    for spec in EXTRA:
        store.reset()
        run = process(spec)
        codes = [i["code"] for i in run["data"].get("result", {}).get("issues", [])]
        ok = run["status"] == spec["expect"] and (spec["code"] in codes if spec["code"] else not codes)
        failures += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {spec['file']:42} {run['status']:9} {run['headline']}  {codes}  "
              f"[{run['data'].get('reader', '-')}]", flush=True)
    print("\nAll behaved as expected." if not failures else f"\n{failures} did not behave as expected.")
    sys.exit(bool(failures))
