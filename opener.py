""""Open on Mac": bring Hermes Desktop forward on the session that holds the draft.

Three tries, each allowed to fail: ask the Otomime Desktop plugin to open the session (works only where Hermes
delivers plugin events to Desktop windows), bring Hermes Desktop to the front, and copy the session id so the person
can paste it into Hermes's search (the findings' fallback)."""
from __future__ import annotations

import logging
import subprocess

HERMES_BUNDLE_ID = "com.nousresearch.hermes-bundled"

log = logging.getLogger("otomime")


def _broadcast(plugin_id: str, event: str, payload: dict) -> None:
    from hermes_cli.plugin_events import broadcast_plugin_event
    broadcast_plugin_event(plugin_id, event, payload)


def open_session(session_id: str, *, run=subprocess.run, broadcast=None) -> None:
    steps = (
        ("broadcast", lambda: (broadcast or _broadcast)("otomime", "open_session", {"sessionId": session_id})),
        ("open", lambda: run(["/usr/bin/open", "-b", HERMES_BUNDLE_ID], timeout=5)),
        ("copy", lambda: run(["/usr/bin/pbcopy"], input=session_id.encode(), timeout=5)),
    )
    for name, step in steps:
        try:
            step()
        except Exception as e:
            log.info("open on mac: %s failed (%s)", name, type(e).__name__)
