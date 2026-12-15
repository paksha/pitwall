import json
import os
import subprocess
import sys
from pathlib import Path


def test_demo_is_isolated_and_exercises_the_pipeline(tmp_path):
    cache = tmp_path / "unused-cache"
    result = subprocess.run(
        [Path(sys.executable).with_name("pitwall"), "demo"], cwd=tmp_path,
        env={**os.environ, "CODEX_HOME": str(tmp_path / "missing"),
             "PITWALL_INDEX_DIR": str(cache)}, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert not cache.exists()
    html = (tmp_path / "pitwall-demo.html").read_text()
    payload = html.split('<script id="snapshot" type="application/json">')[1].split("</script>")[0]
    data = json.loads(payload)
    assert data["demo"]
    assert data["coverage"]["partial"] == 1
    assert data["health"]["records"]["unknown"] == 1
    assert {row["method"] for row in data["rows"]} == {"response", "counter"}
    turns = [t for session in data["timings"].values() for t in session.values()]
    assert any((t["duration"], t["summed"], t["covered"], t["peak"]) ==
               (35000, 40000, 30000, 2) for t in turns)
