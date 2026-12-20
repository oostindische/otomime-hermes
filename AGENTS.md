# otomime-hermes — rules for agents

The `otomime` Hermes plugin: Hermes (the soul) drives Otomime (the body) through Otomime for Mac's soul socket
(`otomime-contracts/docs/SOUL-SOCKET.md`). The repository root is the plugin.

- Agents never commit, stage, branch, tag or push. The owner reviews and commits.
- Never write to `~/.hermes`, and never run `hermes plugins install|enable|remove`, `hermes config set` or
  `hermes gateway …` against the owner's home. Anything that runs Hermes uses a throwaway `HERMES_HOME` under the
  scratchpad or the test's temp dir.
- Use only the Python standard library at runtime: `pyproject.toml` declares `dependencies = []`, so installing the
  plugin asks the user nothing.
- Disk writes stay rare and bounded. The plugin writes no files of its own, except the status relay's socket
  (`$HERMES_HOME/otomime-status.sock`, owner-only, made once per gateway start and removed on stop; it holds no
  data). Hermes writes its log lines to disk, so
  log on events (linked, lost, card shown, refused), never per frame, heartbeat, presence or failed redial, and never
  in a loop that can spin. (Google's Antigravity rewrote a growing log about once a second and wore out users' SSDs;
  December 2026.)
- Logs go through `logging.getLogger("otomime")`. They may carry ids (at most 8 characters), frame types, reason codes,
  counts and timings. They never carry utterance, reply, card or page text, commands, URLs, the socket path's user
  part, or config values.
- Import only Hermes modules on its public list (`hermes_cli/data/plugin_api.json`) where one exists. The allowed
  exceptions, each imported inside a function with a fallback: `gateway.session_context.get_session_env` and
  `hermes_cli.plugin_events.broadcast_plugin_event`.
- Hermes imports happen only inside `adapter.py`, `hooks.py`, `opener.py` and inside `register()`. `__init__.py`
  imports nothing from Hermes at module level.
- User-facing copy says "Otomime", never "Oto".
- Run `scripts/check.sh` before saying a task is done.
