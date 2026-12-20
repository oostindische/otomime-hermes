import glob
import shutil
import subprocess
from pathlib import Path

import pytest

from otomime_plugin.opener import HERMES_BUNDLE_ID, open_session

ROOT = Path(__file__).resolve().parent.parent
NODE = sorted(glob.glob("/Applications/Hermes Agent.app/Contents/Resources/agent-payload/tools/node-*/bin/node"))


def test_open_session_brings_hermes_forward_and_copies_the_id():
    runs, broadcasts = [], []

    def run(args, **kw):
        runs.append((args, kw.get("input")))

    open_session("sess-1", run=run, broadcast=lambda *a: broadcasts.append(a))
    assert broadcasts == [("otomime", "open_session", {"sessionId": "sess-1"})]
    assert runs == [(["/usr/bin/open", "-b", HERMES_BUNDLE_ID], None), (["/usr/bin/pbcopy"], b"sess-1")]
    assert HERMES_BUNDLE_ID == "com.nousresearch.hermes-bundled"


def test_open_session_survives_every_step_failing():
    def boom(*a, **k):
        raise OSError("no")
    assert open_session("sess-1", run=boom, broadcast=boom) is None


@pytest.mark.skipif(not NODE, reason="Hermes's bundled node not found")
def test_the_desktop_plugin_parses_and_listens_for_open_session(tmp_path):
    source = (ROOT / "desktop" / "plugin.js").read_text()
    assert "plugin.otomime.open_session" in source and "openSessionWindow" in source
    copy = tmp_path / "plugin.mjs"
    shutil.copy(ROOT / "desktop" / "plugin.js", copy)
    subprocess.run([NODE[-1], "--check", str(copy)], check=True, capture_output=True)
