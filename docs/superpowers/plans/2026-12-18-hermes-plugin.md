# Hermes plugin — plumbing (plan 5a) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Hermes drives Otomime as its body. The `otomime` plugin makes Otomime a Hermes messaging platform over the Mac app's soul socket:
- what the person says reaches Hermes as a message;
- Hermes's replies are spoken;
- its approvals become cards on the phone, and a card answer resolves the approval;
- its work shows as Oto's status;
- the Oto tools are offered to the model;
- a verified action reports a `result`.

**Architecture:**
- The repository root is the plugin, laid out like Hermes's own Weixin plugin: `plugin.yaml`, `__init__.py`, the modules, and `desktop/plugin.js`.
- Everything that does not need Hermes is plain Python, tested under the Python that ships with Hermes, using a fake Mac app socket. That covers the frame codec, the socket client, approval-card bookkeeping, chat rotation, status mapping, the result rule and the tool handlers.
- Two thin modules, `adapter.py` and `hooks.py`, import Hermes. They are tested with Hermes's real classes against the same fake socket.
- `register()` only registers things. It opens no socket and starts no thread, because `hermes plugins validate` runs it with a 10 s budget.

**Tech Stack:**
- Python 3.14.9 (the interpreter inside Hermes Agent.app) and the Python standard library only: `asyncio` Unix sockets, `json`.
- pytest 9.1.1 and pytest-asyncio 1.4.0 (dev only).
- Hermes Agent v1.0.4 (commit 3158e07).
- The Desktop half is plain ESM JavaScript.

**Spec:** `otomime-contracts/docs/superpowers/specs/2026-12-17-design-update-soul-body.md`:
- §6.6 (the Hermes adapter)
- §6.4 (Oto tools)
- §5.2 (truthfulness)
- §8 (privacy)
- S4 (long drafts are reviewed in Hermes Desktop)

**Protocol:** `otomime-contracts/docs/SOUL-SOCKET.md` (protocol 1). The plugin is the soul side and never deviates from it.

**Builds on:**
- Findings `otomime-contracts/docs/spikes/2026-12-soul-body-findings.md` §A: plugin APIs observed on Hermes v1.0.4.
- API notes with file:line for every Hermes call used here: `/private/tmp/claude-501/s/446061813722/scratchpad/hermes-api-notes.md`. Executors read the section a task names; nothing there overrides this plan.
- The Mac side, plans 4b and 4c in `otomime-app`: it listens on the socket, its 4c setup checklist looks for a plugin named `otomime`, and its install link uses the repo `oostindische/otomime-hermes`.

**Out of scope:**
- **Plan 5b (hackathon week, after the cloud Qwen check on 4 Jan):**
  - the skills: morning brief, inbox triage, Mandarin reply, report review, handoff;
  - the cron brief;
  - the action rules for the chosen email connector (Task 6 ships the mechanism with an empty table);
  - cloud Qwen configuration;
  - checking a draft's numbers, dates and names against its source.
- Conversation continuity after a cron delivery (5b decides with the skills).
- Standalone cron delivery while the gateway is down: Hermes queues the delivery for the live adapter (Task 4 ruling).
- The Mac app's own URL filter on `say` (raised with the owner; this plugin filters on its side, Task 1).

## Global Constraints

**Repo rules** (written into `AGENTS.md` by Task 1)
- Agents never commit, stage, branch, tag or push. The owner reviews and commits. Every "Commit" step below means: stop at a clean state and leave the change uncommitted.
- Never write to `~/.hermes`, and never run `hermes plugins install|enable|remove`, `hermes config set` or `hermes gateway …` against the owner's home. Anything that runs Hermes uses a throwaway `HERMES_HOME` under the scratchpad or the test's temp dir.
- Use only the Python standard library at runtime: `pyproject.toml` declares `dependencies = []`, so installing the plugin asks the user nothing.
- **Logs** go through `logging.getLogger("otomime")`. They may carry ids (at most 8 characters), frame types, reason codes, counts and timings. They never carry:
  - utterance, reply, card or page text;
  - commands;
  - URLs;
  - the socket path's user part;
  - config values.
- Import only Hermes modules on its public list (`hermes_cli/data/plugin_api.json`) where one exists:
  - `gateway.config`, `gateway.platforms.base`, `gateway.platforms.event`;
  - `tools.approval:resolve_gateway_approval_card`.

  `gateway.session_context.get_session_env` and `hermes_cli.plugin_events.broadcast_plugin_event` are the two allowed exceptions (no public equivalent; the validator only warns). Each is imported inside a function with a fallback.
- Hermes imports happen only inside `adapter.py`, `hooks.py`, `opener.py` and inside `register()`. `__init__.py` imports nothing from Hermes at module level, so the pure modules are testable anywhere.

**Hermes facts** (v1.0.4, API notes §1–§7)
- Plugin `name: otomime`, `kind: platform`, `version: 0.1.0`, `requires_hermes: ">=1.0.4"`, `manifest_version: 2`.
- `plugin.yaml` lists every tool in `provides_tools` and every hook in `provides_hooks`; `hermes plugins validate` fails otherwise.
- Platform name `otomime`, label `Otomime`.
  - `env_enablement_fn` always returns `{"socket": <path>}`, so the platform is enabled whenever the plugin is.
  - `trusted_inbound=True`: the only inbound source is the Mac app's 0600 socket.
- Session key: `agent:main:otomime:dm:<chat_id>`.
  - After a deny, Hermes refuses the same outcome for the rest of that session, so a chat whose approval did not end in "once" is retired.
- Approvals:
  - Resolve with `resolve_gateway_approval_card(session_key, choice, request_id)`; choices are `once` and `deny` only. The phone never grants `session` or `always`.
  - Hermes's own approval timeout defaults to 300 s, fail-closed. Hermes tells the adapter through `edit_message(chat_id, <message id returned for the card>, …)`, or through `send` when no id was returned.
- Hook payloads `pre_tool_call`, `post_tool_call` and `subagent_start` carry no platform. Filter them with `ctx.session_surface() == "otomime"`.
- Tool handlers return a `str` (JSON) and run off the adapter's loop. They reach the socket with `asyncio.run_coroutine_threadsafe` on the loop saved in `connect()`.

**Values**

| Name | Value |
|---|---|
| Socket path | `~/Library/Application Support/Otomime/soul.sock` (override for tests: env `OTOMIME_SOUL_SOCKET`) |
| Hello frame | `{"t":"hello","protocol":1,"soul":"Hermes","version":<Hermes version or "unknown">}` |
| Redial delays | 1 s, 2 s, 4 s, then every 10 s |
| `say` limit | 8000 characters |
| Line limit | 65 536 bytes |
| Card TTL | 240 000 ms (under Hermes's 300 s default, so the phone expires first) |
| Chat retired after | 30 min with no utterance, or an approval that ended in anything but "once" |
| Tool timeouts | `oto_ask`: its `ttlMs` + 10 s; every other tool: 20 s |

**Copy** (user-facing; English; ASCII apostrophe; "Otomime", never "Oto")
- Card options: `Approve`, `Open on Mac`, `Skip`.
- Exec approval title: `Allow <description>?`. When the description is empty or the title is over 60 characters: `Allow a command on your Mac?`.
- `say` cut short: the cut text plus ` The rest is in Hermes on your Mac.`
- A URL in speech becomes `a link`.

## Review Focus

1. **The Mac app quits or restarts during a turn.** A pending tool call answers `{"error":"no_body"}` at once, not after its timeout. Replies sent while unlinked are dropped and logged by count, and the link redials. Owner: Task 2, `a lost link fails pending requests at once`.
2. **A second Hermes process loads the plugin**, for example a gateway and a `hermes serve`. Each `bye replaced` would steal the socket back in a loop. The plugin stops redialing after `replaced` and logs it once. Owner: Task 2, `replaced stops redialing`.
3. **Reply text a phone must never get:**
   - URLs (spec §8);
   - Markdown symbols read aloud;
   - code blocks;
   - more than 8000 characters (the Mac app refuses it with `say_too_long`, and nothing would be spoken).

   Owner: Task 1, the `speakable` and `fit_say` tests.
4. **An approval card answered late, twice, or never** (expired, or withdrawn when the phone drops). Hermes must never run on such a card, and the agent must be unblocked at once (`deny`), not after 300 s. A repeated answer resolves nothing. Owner: Task 3, `expired and withdrawn resolve deny once`; Task 4, `an expired card unblocks hermes with deny`.
5. **A tool runs where there is no Otomime link** (a CLI session, or the gateway before the Mac app is up), or from a worker thread while the loop is busy. It answers an error string, never hangs and never raises. Owner: Task 5, `a tool with no link answers no_body` and `a tool called from a worker thread gets its result`.

---

### Task 1: Repository, dev environment, frame codec and speech text

**Files:**
- Create: `AGENTS.md`, `README.md`, `.gitignore` (`.venv/`, `.pytest_cache/`, `__pycache__/`), `pyproject.toml`, `pytest.ini`, `tools/dev-env.sh`, `tools/check.sh`.
- Create: `protocol.py`, `tests/conftest.py`, `tests/test_protocol.py`.
- Modify: `README.md` (replace the one-line stub).

**Interfaces:**
- Produces, in `protocol.py`:
  - `PROTOCOL = 1`, `MAX_LINE_BYTES = 65536`, `SAY_MAX_CHARS = 8000`, `REST_ON_MAC`, `A_LINK`;
  - `class FrameTooLong(ValueError)`;
  - `encode(frame: dict) -> bytes`: compact JSON plus `\n`; raises `FrameTooLong` over `MAX_LINE_BYTES`;
  - `decode(line: bytes) -> dict | None`: `None` for bad JSON, a non-object, or a missing or non-string `t`;
  - `hello(version: str) -> dict`;
  - `speakable(text: str) -> str`;
  - `language_of(text: str) -> str`: `"zh"` or `"en"`;
  - `fit_say(text: str) -> str`.
- Produces: `tests/conftest.py` loads the repository root as package `otomime_plugin` (the Weixin conftest pattern, API notes §9), so tests import `otomime_plugin.protocol`.

- [ ] **Step 1: Write the repo files**
  - **`AGENTS.md`:** the Global Constraints repo rules, verbatim, plus "run `tools/check.sh` before saying a task is done".
  - **`pyproject.toml`:** `[project]` with `name = "otomime-hermes"`, `version = "0.1.0"`, `requires-python = ">=3.11"`, `dependencies = []`.
  - **`pytest.ini`:** `testpaths = tests`, `addopts = --import-mode=importlib`, `asyncio_mode = strict`.
  - **`tools/dev-env.sh`:**
    - creates `.venv` with the `uv` and Python 3.14.9 inside `/Applications/Hermes Agent.app/Contents/Resources/agent-payload/tools/`;
    - installs `pytest==9.1.1 pytest-asyncio==1.4.0`;
    - writes `.venv/lib/python3.14/site-packages/hermes.pth` with two lines, the payload's `hermes-agent` dir and its `venv/lib/python3.14/site-packages`;
    - uses `UV_CACHE_DIR=.venv/.uv-cache`;
    - is idempotent.
  - **`tools/check.sh`:**
    - runs `.venv/bin/python -m pytest -q`;
    - then runs `HERMES_HOME=$(mktemp -d) ~/.local/bin/hermes plugins validate "$PWD"`, which is skipped with a printed notice until `plugin.yaml` exists (Task 8);
    - exits non-zero on any failure.
  - **`README.md`:** what the plugin is, the install command `hermes plugins install oostindische/otomime-hermes --enable`, the dev setup (`tools/dev-env.sh`, `tools/check.sh`), and that Otomime for Mac must be running.

- [ ] **Step 2: Run `tools/dev-env.sh`**

  Expected: `.venv/bin/python -c "import gateway.platforms.base, pytest_asyncio; print('ok')"` prints `ok` with `HERMES_HOME` set to a temp dir.

- [ ] **Step 3: Write the failing tests** in `tests/test_protocol.py`:

```python
def test_hello_is_protocol_one():
    assert hello("1.0.4") == {"t": "hello", "protocol": 1, "soul": "Hermes", "version": "1.0.4"}

def test_encode_is_one_compact_line():
    assert encode({"t": "status", "state": "working"}) == b'{"t":"status","state":"working"}\n'

def test_encode_refuses_a_line_over_the_limit():
    with pytest.raises(FrameTooLong):
        encode({"t": "say", "id": "s1", "text": "a" * 65536})

@pytest.mark.parametrize("line", [b"not json\n", b"[1]\n", b'{"x":1}\n', b'{"t":3}\n'])
def test_decode_rejects_what_is_not_a_frame(line):
    assert decode(line) is None

def test_speakable_replaces_urls():
    assert speakable("See https://example.com/a?b=1 now") == "See a link now"

def test_speakable_drops_markdown_and_code():
    text = "# Title\n**Done.** Use `x`.\n```\nprint(1)\n```\n- one\n[the doc](https://x.y/z)"
    assert speakable(text) == "Title\nDone. Use x.\none\nthe doc"

def test_language_of_mandarin_and_english():
    assert language_of("您好，样品已经寄出。") == "zh"
    assert language_of("The samples shipped on Monday.") == "en"
    assert language_of("Reply to 李伟 about the report") == "en"

def test_fit_say_keeps_short_text():
    assert fit_say("Done.") == "Done."

def test_fit_say_cuts_at_a_sentence_and_says_where_the_rest_is():
    text = ("One sentence here. " * 600).strip()
    out = fit_say(text)
    assert len(out) <= 8000
    assert out.endswith("here. The rest is in Hermes on your Mac.")
```

- [ ] **Step 4: Run it to see it fail**

  Run: `.venv/bin/python -m pytest -q tests/test_protocol.py`. Expected: errors, because `protocol` does not exist yet.

- [ ] **Step 5: Implement `protocol.py`**
  - **`speakable`:**
    - drops fenced code blocks entirely;
    - keeps inline code text without the backticks;
    - turns `[label](url)` into its label;
    - turns any other `http(s)://…` or `www.…` run into `A_LINK`;
    - strips leading `#`, `>`, `-`, `*` and `1.` markers and the `**`/`__`/`*`/`_` emphasis;
    - collapses blank lines.
  - **`language_of`:** `"zh"` when CJK Unified Ideographs are at least 30 % of the letters, otherwise `"en"`.
  - **`fit_say`:** when over the limit, cuts at the last sentence end (`.`, `!`, `?`, `。`, `！`, `？`) that leaves room for `REST_ON_MAC`, or else at the last space.

- [ ] **Step 6: Run it to see it pass**

  Run: `tools/check.sh`. Expected: all pass, and the validate-skipped notice.

- [ ] **Step 7: Commit** (owner): leave uncommitted.

### Task 2: The soul link: dial, hello, redial, requests

**Files:**
- Create: `link.py`, `tests/fakemac.py`, `tests/test_link.py`.

**Interfaces:**
- Consumes: `protocol.encode`, `decode`, `hello`.
- Produces, in `link.py`:
  - `REDIAL_DELAYS = (1.0, 2.0, 4.0, 10.0)`; the last value repeats.
  - `class LinkLost(Exception)`.
  - `class SoulLink(socket_path: str, version: str, on_frame: Callable[[dict], Awaitable[None]], delays: Sequence[float] = REDIAL_DELAYS)`, with:
    - `start() -> None`: on a running loop, starts the dial task and saves the loop;
    - `async stop() -> None`;
    - `linked: bool`: true after `welcome`, false on loss;
    - `welcome: dict | None`;
    - `stopped_reason: str | None`: `"replaced"` or `"protocol_mismatch"`;
    - `async send(frame: dict) -> bool`: false when not linked; a refused frame (`FrameTooLong`) returns false and is logged;
    - `async request(frame: dict, timeout_s: float) -> dict`: sets `frame["id"] = f"k{n}"`, sends it, and returns the matching `tool.result`. It raises `LinkLost` when not linked or when the link drops while waiting, and `TimeoutError` after `timeout_s`;
    - `post(frame: dict) -> None`: callable from any thread; schedules `send` on the saved loop; a no-op before `start()`;
    - `request_blocking(frame: dict, timeout_s: float) -> dict`: callable from a non-loop thread; same results as `request`.
  - `on_frame` gets every frame except `welcome` (kept in `welcome`) and `tool.result` (routed to its waiter). `bye` and `error` are passed on too.
- Produces, in `tests/fakemac.py`, a test double of the Mac app: `FakeMac(path)` with:
  - `async start()`, `async close()`, `async push(frame)`;
  - `frames: list[dict]`, `async wait_for(t: str, timeout=2.0) -> dict`, `connections: int`;
  - it answers `hello` with a `welcome` (`phone: true`, all four capabilities) and keeps the connection.

  The socket path comes from `short_socket_path()`, which returns `tempfile.mkdtemp(prefix="om", dir="/tmp") + "/s.sock"`. macOS caps a Unix socket path at 104 bytes, and pytest's `tmp_path` is longer.

- [ ] **Step 1: Write the failing tests** in `tests/test_link.py`, all `@pytest.mark.asyncio`, with delays scaled down to `(0.01, 0.02, 0.04, 0.1)`:
  - `test_hello_first_then_linked`: the first frame FakeMac sees is `hello("1.0.4")`; `linked` becomes true; `welcome["phone"] is True`.
  - `test_redials_when_the_mac_app_starts_later`: start the link with no server; start FakeMac 0.05 s later; `linked` within 1 s.
  - `test_redials_after_shutdown`: FakeMac pushes `bye shutdown` and closes; restart it; `connections == 2` and linked again.
  - `test_replaced_stops_redialing`: push `bye replaced` and close; restart FakeMac; after 0.5 s `connections == 1`, `stopped_reason == "replaced"`.
  - `test_protocol_mismatch_stops_redialing`: the same, with `bye protocol_mismatch`.
  - `test_request_gets_its_tool_result`: FakeMac answers `tool.call` id X with `{"t":"tool.result","id":X,"ok":true,"result":{}}`; `request` returns it.
  - `test_a_lost_link_fails_pending_requests_at_once`: FakeMac never answers and closes 0.05 s after the call; `request(…, timeout_s=10)` raises `LinkLost` within 0.5 s.
  - `test_send_when_unlinked_is_false`: `await link.send(...)` before any server exists returns `False`.
  - `test_frames_reach_on_frame_in_order`: push `utterance` then `presence`; `on_frame` gets both, in order.
  - `test_bad_lines_are_skipped`: FakeMac writes `b"nope\n"` then an `utterance`; `on_frame` gets only the utterance.
  - `test_request_blocking_from_a_thread`: call `request_blocking` in `asyncio.to_thread`; the result arrives.

- [ ] **Step 2: Run them to see them fail**

  Run: `.venv/bin/python -m pytest -q tests/test_link.py`. Expected: import errors.

- [ ] **Step 3: Implement `link.py`**
  - Use `asyncio.open_unix_connection(path, limit=MAX_LINE_BYTES + 1)`.
  - The dial loop waits `delays[min(attempt, len-1)]` between failures and resets `attempt` after a `welcome`.
  - Before `welcome`, frames other than `bye` and `error` are dropped.
  - Pending request futures are failed with `LinkLost` on loss.

- [ ] **Step 4: Run them to see them pass**

  Run: `tools/check.sh`. Expected: all pass.

- [ ] **Step 5: Commit** (owner): leave uncommitted.

### Task 3: Approval cards, chat rotation and status

**Files:**
- Create: `cards.py`, `chats.py`, `status.py`, `tests/test_cards.py`, `tests/test_chats.py`, `tests/test_status.py`.

**Interfaces:**
- Produces, in `cards.py`:
  - `CARD_TTL_MS = 240_000`; `APPROVE`, `OPEN_ON_MAC`, `SKIP` (the copy).
  - `@dataclass(frozen=True) class ApprovalRequest`, with fields:
    - `session_key: str`
    - `request_id: str | None`
    - `chat_id: str`
    - `title: str`
    - `can_approve: bool`
    - `session_id: str | None`
  - `approval_title(command: str, description: str) -> str`:
    - a command ending in `(plugin approval rule)` gives the description itself (Task 6 writes it);
    - otherwise `Allow <description>?`;
    - falls back to the copy when the description is empty or the title would be over 60 characters;
    - the result is passed through `speakable` and holds no URL.
  - `class Approvals(clock: Callable[[], float] = time.monotonic)`, with:
    - `show(req: ApprovalRequest, can_open: bool, ttl_ms: int = CARD_TTL_MS) -> dict`: returns a `card` frame with id `c{n}`, kind `approval`, the title, and the options:
      - `once`/`Approve` when `can_approve`;
      - `open`/`Open on Mac` when `can_open` and `req.session_id`;
      - `deny`/`Skip`;
      - no default option.
    - `message_id(card_id: str) -> str`: the id `_send_exec_approval_prompt` returns; the card id itself.
    - `answer(frame: dict) -> Outcome | None`: `None` for an unknown or already-answered card id. Otherwise `Outcome(kind, req, choice)`:
      - `accepted` + `once` → `("resolve", req, "once")`;
      - `accepted` + `deny`, `expired` or `withdrawn` → `("resolve", req, "deny")`;
      - `accepted` + `open` → `("open", req, None)`; the card is closed, and the caller shows a new card with `remaining_ms(card_id)`.
    - `remaining_ms(card_id: str) -> int`: time left from its first show, floored at 0; a reshown card keeps its original deadline.
    - `timed_out(message_id: str) -> str | None`: Hermes timed out first. Returns the open card's id (for `card.dismiss`) and forgets it; `None` if already answered.
- Produces, in `chats.py`:
  - `IDLE_ROTATE_S = 1800`.
  - `class Chats(clock: Callable[[], float] = time.time)`, with:
    - `current() -> str`: the live chat id, `oto-<UTC yyyymmdd-HHMMSS>`, created on first use;
    - `for_utterance() -> str`: rotates when the last utterance was more than `IDLE_ROTATE_S` ago, then records now;
    - `retire(chat_id: str) -> None`: the next `current()` or `for_utterance()` gives a new id; retiring an old id does nothing.
- Produces, in `status.py`:
  - `hook_state(hook: str, **kw) -> str | None`:

    | Hook | State |
    |---|---|
    | `pre_tool_call` for a tool not starting `oto_` | `working` |
    | `subagent_start` | `working` |
    | `pre_approval_request` | `needs_you` |
    | `post_approval_response` with `choice == "once"` | `working` |
    | `on_session_end`, `completed` | `done` |
    | `on_session_end`, `failed` | `failed` |
    | `on_session_end`, `interrupted` | `idle` |
    | anything else | `None` |

  - `class StatusTracker(post: Callable[[dict], None])`, with `set(state: str) -> None`: posts `{"t":"status","state":state}` only when it differs from the last one posted.

- [ ] **Step 1: Write the failing tests**
  - `tests/test_cards.py`:
    - `test_approval_card_offers_approve_open_skip`: `show(req, can_open=True)` has the options `[once/Approve, open/Open on Mac, deny/Skip]`, `ttlMs` 240000, kind `approval`.
    - `test_deny_only_request_offers_no_approve`: with `can_approve=False`, the options are `[open, deny]`.
    - `test_no_open_without_a_session_id`.
    - `test_titles`:
      - `approval_title("rm -rf x", "recursive delete") == "Allow recursive delete?"`;
      - `approval_title("send_email (plugin approval rule)", "Send the reply to Li Wei?") == "Send the reply to Li Wei?"`;
      - `approval_title("x", "")` is the fallback;
      - a 70-character description gives the fallback;
      - `approval_title("x", "fetch https://a.b/c")` contains no `http`.
    - `test_accept_once_resolves_once`.
    - `test_expired_and_withdrawn_resolve_deny_once`: each resolves `deny`; a second answer for the same card returns `None`.
    - `test_open_then_reshow_keeps_the_deadline`: with a fake clock, show at t=0, open at t=100 s, `remaining_ms == 140000`; the reshown card's `ttlMs` is 140000.
    - `test_hermes_timeout_dismisses_the_open_card`: `timed_out(message_id(c))` returns `c`; a later `answer` for `c` returns `None`.
  - `tests/test_chats.py`:
    - `test_same_chat_within_half_an_hour`;
    - `test_new_chat_after_half_an_hour`;
    - `test_retired_chat_is_replaced`;
    - `test_retiring_an_old_chat_keeps_the_current`.
  - `tests/test_status.py`: a parametrized case for each row of the mapping, and `test_repeated_states_are_posted_once`.

- [ ] **Step 2: Run them to see them fail.** Expected: import errors.
- [ ] **Step 3: Implement `cards.py`, `chats.py` and `status.py`.**
- [ ] **Step 4: Run them to see them pass**

  Run: `tools/check.sh`. Expected: all pass.

- [ ] **Step 5: Commit** (owner): leave uncommitted.

### Task 4: The platform adapter

**Files:**
- Create: `adapter.py`, `tests/test_adapter.py`.

**Interfaces:**
- Consumes:
  - `SoulLink` (Task 2);
  - `Approvals`, `ApprovalRequest`, `approval_title` (Task 3);
  - `Chats`, `StatusTracker` (Task 3);
  - `speakable`, `fit_say`, `language_of` (Task 1);
  - `open_session` (Task 7), injected as `opener: Callable[[str], None]`.
- Produces, in `adapter.py`:
  - `socket_path() -> str`: env `OTOMIME_SOUL_SOCKET`, otherwise the Values path.
  - `current() -> OtomimeAdapter | None`: the running adapter. Tools (Task 5) and hooks (Task 6) reach the link through it.
  - `class OtomimeAdapter(BasePlatformAdapter)`, with:
    - `__init__(config: PlatformConfig, *, opener=None, link_factory=SoulLink)`;
    - `link: SoulLink`, `approvals: Approvals`, `chats: Chats`, `status: StatusTracker` (posting through `post`);
    - `post(frame: dict) -> None`: callable from any thread; delegates to `link.post`;
    - `connect(*, is_reconnect=False) -> bool`: starts the link, `_mark_connected()`, `_wire_plugin_handlers(None)`, returns `True` even when the Mac app is not up;
    - `disconnect()`;
    - `send(chat_id, content, reply_to=None, metadata=None) -> SendResult`;
    - `edit_message(chat_id, message_id, content, *, finalize=False) -> SendResult`;
    - `_send_exec_approval_prompt(prompt) -> SendResult`;
    - `get_chat_info(chat_id) -> {"name": chat_id, "type": "dm"}`;
    - `note_session(session_key: str, session_id: str) -> None`: Task 6's `pre_approval_request` hook calls it so a card can offer "Open on Mac".
- Behaviour:
  - **`utterance`:** `chat_id = chats.for_utterance()`, then the adapter sends `status thinking`, then calls `handle_message(MessageEvent(text, TEXT, source=build_source(chat_id, chat_name="Otomime", chat_type="dm", user_id="owner", user_name="owner", message_id=<utterance id>), message_id=<utterance id>, timestamp=now))`.
  - **`send`:**
    - metadata `_interim_send` → nothing is spoken, `status working`; returns success;
    - metadata `job_id` (cron) → `notify`;
    - otherwise `say`.
    - The text is `fit_say(speakable(content))`, `lang = language_of(content)`, id `s{n}`.
    - Empty after `speakable` → nothing is sent; returns success.
    - Not linked → `SendResult(success=False, error="otomime_not_linked", retryable=True)`, so Hermes's cron delivery queues for the live adapter. This is the ruling for having no standalone sender.
  - **`_send_exec_approval_prompt(prompt)`:**
    - builds an `ApprovalRequest`: `can_approve = "once" in prompt.choices`; `title = approval_title(prompt.command, prompt.description)`; `session_id` from `note_session`;
    - posts `status needs_you`, then the card (`can_open = opener is not None`);
    - returns `SendResult(success=True, message_id=approvals.message_id(card_id))`;
    - not linked → `SendResult(success=False, error="otomime_not_linked")`, and Hermes falls back to its text prompt.
  - **`card.answer`:**
    - `resolve` → `resolve_gateway_approval_card(req.session_key, choice, req.request_id)`; when the choice is `deny`, also `chats.retire(req.chat_id)`;
    - `open` → `opener(req.session_id)`, then `show` again with `remaining_ms`;
    - a remaining time of 0 → resolve `deny`.
  - **`edit_message` for an approval card's message id** (Hermes timed out first) → `card.dismiss` and `chats.retire`; returns success. Any other id → `SendResult(success=False)`, so Hermes sends anew.
  - **`body`, `presence`, `speech.interrupted`, `error`, `bye`:** kept or logged by type and code only. `presence` is kept as `last_presence` for hooks.

- [ ] **Step 1: Write the failing tests** in `tests/test_adapter.py`
  - Setup:
    - a fixture sets `HERMES_HOME` to a temp dir and `OTOMIME_SOUL_SOCKET` to `short_socket_path()`;
    - it registers a `PlatformEntry` named `otomime` in `gateway.platform_registry.platform_registry` (the Weixin conftest pattern);
    - it builds `OtomimeAdapter(PlatformConfig(enabled=True))` and replaces `handle_message` with an `AsyncMock`;
    - `resolve_gateway_approval_card` is patched where `adapter.py` looks it up.
  - Tests (`@pytest.mark.asyncio`):
    - `test_an_utterance_becomes_a_message`: FakeMac pushes `utterance u1 "check my inbox"`. `handle_message` gets text `check my inbox`, `source.chat_id` starting `oto-`, `source.platform.value == "otomime"`. FakeMac saw `status thinking` first.
    - `test_a_reply_is_spoken_without_links`: `send(chat, "Done, see https://x.y")` → FakeMac gets `say` with text `Done, see a link`, `lang en`.
    - `test_a_mandarin_reply_is_spoken_in_mandarin`: `lang zh`.
    - `test_interim_messages_are_not_spoken`: `metadata={"_interim_send": True}` → `status working`, no `say`.
    - `test_cron_delivery_is_a_notify`: `metadata={"job_id": "j1"}` → `notify`.
    - `test_send_while_unlinked_is_retryable`: no FakeMac → `success False`, `retryable True`.
    - `test_an_approval_becomes_a_card_and_once_resolves_it`:
      - an `ExecApprovalPrompt(chat_id, session_key, text, actions=[("Approve","once","primary"),("Deny","deny","danger")], command="rm -rf x", description="recursive delete", smart_denied=False, request_id="r1")` gives a `card` titled `Allow recursive delete?` with options `once, deny`;
      - FakeMac answers `accepted once` → `resolve_gateway_approval_card(session_key, "once", "r1")` is called once.
    - `test_deny_retires_the_chat`: answer `accepted deny` → resolved `deny`; the next utterance gets a new chat id.
    - `test_an_expired_card_unblocks_hermes_with_deny`: answer `expired` → resolved `deny`, chat retired.
    - `test_open_on_mac_opens_and_shows_the_card_again`: with `note_session(session_key, "sess-1")` and a recording opener, answer `accepted open` → the opener got `sess-1`; FakeMac got a second `card` with a new id and the same title.
    - `test_hermes_timeout_dismisses_the_card`: `edit_message(chat, <returned message id>, "timed out")` → FakeMac gets `card.dismiss` for that card.
    - `test_connect_succeeds_before_the_mac_app_is_up`: no FakeMac → `connect()` returns `True`; FakeMac starts → linked within 1 s.

- [ ] **Step 2: Run them to see them fail.** Expected: import errors.
- [ ] **Step 3: Implement `adapter.py`.**
  - The Hermes version for `hello` comes from `importlib.metadata.version("hermes-agent")`, with `"unknown"` on any error.
  - The plugin never imports `approval.gate` directly; it imports `from tools.approval import resolve_gateway_approval_card`.
- [ ] **Step 4: Run them to see them pass**

  Run: `tools/check.sh`. Expected: all pass.

- [ ] **Step 5: Commit** (owner): leave uncommitted.

### Task 5: The Oto tools

**Files:**
- Create: `tools.py`, `tests/test_tools.py`.

**Interfaces:**
- Consumes: `adapter.current()` (Task 4), via `link_getter: Callable[[], SoulLink | None]`.
- Produces, in `tools.py`:
  - `TOOLSET = "otomime"`.
  - `TOOL_SCHEMAS: dict[str, dict]`, eight OpenAI-style schemas `{name, description, parameters}`. They match the `SOUL-SOCKET.md` Oto tools table: names, argument names and enums copied exactly, `required` as the table marks.
  - `make_handler(name: str, link_getter) -> Callable[..., str]`: `handler(args, **kwargs)`.
    - It calls `link.request_blocking({"t":"tool.call","name":name,"args":args}, timeout)`.
    - It returns `json.dumps(result_frame["result"])` when `ok`, otherwise `json.dumps({"error": result_frame["error"]})`.
    - No link, or `LinkLost` → `{"error":"no_body"}`. A timeout → `{"error":"timeout"}`.
    - It never raises.
  - Each tool's description tells the model when to use it, in one sentence:
    - `oto_ask`: "Ask the person a short question on Otomime's screen and wait for the tap. Not a security approval."
    - `oto_read_page`: "page text stays on the Mac".

- [ ] **Step 1: Write the failing tests** in `tests/test_tools.py`
  - `test_schemas_match_the_socket_protocol`: the eight names, and for `oto_ask` the parameters `question`, `options` (`maxItems 3`, `minItems 1`) and `ttlMs`, with `required == ["question", "options"]`.
  - `test_a_tool_with_no_link_answers_no_body`: `make_handler("oto_presence", lambda: None)({})` returns `'{"error": "no_body"}'`.
  - `test_a_tool_called_from_a_worker_thread_gets_its_result`: a real `SoulLink` on FakeMac, which answers `oto_presence` with `{"state":"active","idleSeconds":3}`. The handler, called in `asyncio.to_thread`, returns that JSON.
  - `test_a_refused_tool_returns_its_error_code`: FakeMac answers `ok:false, error:"not_followed"` → `{"error":"not_followed"}`.
  - `test_oto_ask_waits_past_its_ttl`: `args ttlMs 50`; FakeMac answers after 0.2 s. The result arrives, because the timeout is 10.05 s, not 20 s.
  - `test_a_tool_that_times_out_answers_timeout`: monkeypatch the default timeout to 0.1 s; FakeMac never answers → `{"error":"timeout"}`.

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement `tools.py`.**
- [ ] **Step 4: Run them to see them pass**

  Run: `tools/check.sh`. Expected: all pass.

- [ ] **Step 5: Commit** (owner): leave uncommitted.

### Task 6: Hooks, verified results, and the send gate

**Files:**
- Create: `results.py`, `hooks.py`, `tests/test_results.py`, `tests/test_hooks.py`.
- Modify: `adapter.py`, `tests/test_adapter.py`.

**Interfaces:**
- Produces, in `results.py`:
  - `@dataclass(frozen=True) class ActionRule`, with fields `tool: str`, `success_key: str`, `title: Callable[[dict], str]`.
  - `ACTION_RULES: tuple[ActionRule, ...] = ()`. Plan 5b adds the email connector's rule.
  - `class Results(rules, post: Callable[[dict], None])`, with:
    - `gate(tool_name: str, args: dict) -> dict | None`: for a ruled tool, `{"action":"approve","message":<title(args)>,"rule_key":"otomime:<tool>"}`.
    - `card_accepted(session_key: str, card_id: str) -> None`.
    - `tool_finished(session_key: str, tool_name: str, status: str, result: str) -> None`. For a ruled tool:
      - `done` only when `status == "ok"` and `json.loads(result)` holds a non-empty `success_key`;
      - `failed` when `status == "error"`;
      - otherwise `unverified` with reason `no_success_id`;
      - carries the session's last accepted `cardId`, which is used once and then cleared;
      - result id `r{n}`.

      An unruled tool posts nothing.
- Produces, in `hooks.py`:
  - `register_hooks(ctx, results: Results) -> None`. It registers:
    - `pre_tool_call`, `post_tool_call`, `subagent_start`, `pre_approval_request`, `post_approval_response`, `on_session_end`;
    - each filtered to Otomime sessions: the `platform` kwarg where present, otherwise `ctx.session_surface() == "otomime"`;
    - each sets `adapter.current().status` (state from `hook_state`) or calls `adapter.current().post`, and does nothing when there is no adapter.
  - The session key in `pre_tool_call` and `post_tool_call` comes from `get_session_env("HERMES_SESSION_KEY")`, imported inside the function. If it is missing, the frame is not posted.
  - `pre_approval_request` also calls `adapter.current().note_session(session_key, session_id)`.
  - The adapter's `card.answer` `once` path calls `results.card_accepted`. Task 4's adapter takes the `Results` instance as `results=` (default `None`), and this task adds that wiring and its test.
  - Every hook body is wrapped so an exception is logged by type and the hook returns `None`. `pre_tool_call` returns the gate's dict, or `None`. Hermes blocks the tool when `pre_tool_call` raises, so it must never raise.

- [ ] **Step 1: Write the failing tests**
  - `tests/test_results.py`, with `rule = ActionRule("send_mail", "id", lambda a: f"Send the email to {a['to']}?")`:
    - `test_gate_asks_for_ruled_tools_only`;
    - `test_done_needs_ok_and_the_success_id`: `status ok` and result `{"id":"m1"}` → `done`;
    - `test_ok_without_the_id_is_unverified`: `status ok` and `{"ok":false}` → `unverified`, `no_success_id`;
    - `test_error_is_failed`;
    - `test_done_carries_the_accepted_card_once`: after `card_accepted(sk, "c3")`, the first result carries `cardId c3` and the second none;
    - `test_unruled_tools_post_nothing`.
  - `tests/test_hooks.py`: a fake `ctx` records `register_hook` and sets `session_surface()`. A fake `adapter.current()` records its posts.
    - `test_hooks_ignore_other_platforms`: surface `telegram` → nothing posted, and the gate returns `None`.
    - `test_pre_tool_call_sets_working_and_gates`: with the rule above and surface `otomime`, it returns the approve dict.
    - `test_a_hook_that_throws_returns_none`.
    - `test_approval_note_reaches_the_adapter`.

- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement `results.py` and `hooks.py`**, and add the `results=` wiring to `adapter.py` with its test, `test_an_accepted_card_is_remembered_for_the_result`.
- [ ] **Step 4: Run them to see them pass**

  Run: `tools/check.sh`. Expected: all pass.

- [ ] **Step 5: Commit** (owner): leave uncommitted.

### Task 7: Open on Mac, and the Hermes Desktop half

**Files:**
- Create: `opener.py`, `desktop/plugin.js`, `tests/test_opener.py`.

**Interfaces:**
- Produces, in `opener.py`:
  - `HERMES_BUNDLE_ID = "com.nousresearch.hermes-bundled"`.
  - `open_session(session_id: str, *, run=subprocess.run, broadcast=None) -> None`. It does three things, each failure logged by type and never raised:
    1. **Broadcast:** `broadcast("otomime", "open_session", {"sessionId": session_id})`. The default is `hermes_cli.plugin_events.broadcast_plugin_event`, imported inside the function; it is a logged no-op outside `hermes serve` (API notes §8).
    2. **Bring Hermes Desktop forward:** `run(["/usr/bin/open", "-b", HERMES_BUNDLE_ID], timeout=5)`.
    3. **Copy the session id** with `run(["/usr/bin/pbcopy"], input=session_id.encode(), timeout=5)`, the findings' fallback, so the person can paste it into Hermes's search.
- Produces, in `desktop/plugin.js`, a plain ESM module:
  - its default export is `{ id: "otomime", name: "Otomime", register(ctx) }`;
  - `register` subscribes `ctx.host.onEvent("plugin.otomime.open_session", ({ sessionId }) => window.hermesDesktop?.openSessionWindow?.(sessionId))` and ignores a missing bridge;
  - imports nothing.

  `hermes plugins validate` warns on the raw `window.hermesDesktop` use. That is accepted and noted in `README.md`.

- [ ] **Step 1: Write the failing tests** in `tests/test_opener.py`:
  - `test_open_session_brings_hermes_forward_and_copies_the_id`: a recording `run` and `broadcast`. `broadcast` got `("otomime", "open_session", {"sessionId": "sess-1"})`; `run` got the `open -b` call and then `pbcopy` with input `b"sess-1"`.
  - `test_open_session_survives_every_step_failing`: `run` and `broadcast` both raise; `open_session` returns `None`.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement `opener.py` and `desktop/plugin.js`.**
- [ ] **Step 4: Run them to see them pass**

  Run: `tools/check.sh`. Expected: all pass.

- [ ] **Step 5: Commit** (owner): leave uncommitted.

### Task 8: `register()`, the manifest, validation and a real gateway run

**Files:**
- Create: `plugin.yaml`, `__init__.py`, `tests/test_register.py`.
- Modify: `README.md` (status and the device check).
- Modify: `/Users/kobar/Code/otomime/spikes/soul-body/DEVICE-CHECKLIST.md`, adding section `## I · Hermes plugin`.
- Modify: `otomime-contracts/docs/superpowers/plans/2026-12-17-soul-body-roadmap.md`, linking this plan from row 5 as "5a plumbing" and naming 5b.

**Interfaces:**
- Consumes: every earlier task.
- Produces, `register(ctx) -> None`:
  - It builds one `Results(ACTION_RULES, post)`, where `post` calls `adapter.current().post` when there is an adapter.
  - **`ctx.register_platform`:**
    - `name="otomime"`, `label="Otomime"`;
    - `adapter_factory=lambda cfg: OtomimeAdapter(cfg, opener=open_session, results=results)`;
    - `check_fn=lambda: True`, `validate_config=lambda cfg: True`, `is_connected=lambda cfg: True`;
    - `env_enablement_fn=lambda: {"socket": socket_path()}`, `trusted_inbound=True`;
    - `cron_deliver_env_var="OTOMIME_HOME_CHANNEL"`;
    - `pii_safe=True`, `max_message_length=0`, `emoji="🫧"`;
    - `platform_hint`: "You are speaking through Otomime, a small robot on the person's desk. Your replies are spoken aloud by an iPhone voice: answer in one to three short sentences, no lists, no links, no Markdown. Put long text (drafts, reports) in a document in this session and say that it is ready on the Mac."
  - Then one `ctx.register_tool(name, TOOLSET, TOOL_SCHEMAS[name], make_handler(name, …), description=…, default_platforms=("otomime",))` per tool.
  - Then `register_hooks(ctx, results)`.
  - It opens no socket and starts no task or thread.
- `plugin.yaml`:
  - `name: otomime`, `label: Otomime`, `kind: platform`, `version: 0.1.0`;
  - `description: "Otomime: Hermes speaks, shows and asks through a small robot on your desk."`;
  - `author: Otomime`, `manifest_version: 2`, `requires_hermes: ">=1.0.4"`;
  - `provides_tools`: the eight names;
  - `provides_hooks`: the six names.

- [ ] **Step 1: Write the failing tests** in `tests/test_register.py`, with a recording `_Ctx` that records `register_platform`, `register_tool` and `register_hook` and offers `session_surface()`:
  - `test_register_offers_the_platform_tools_and_hooks`: one platform named `otomime` with `trusted_inbound=True`; eight tools, each with `default_platforms == ("otomime",)`; the six hooks.
  - `test_the_manifest_lists_what_register_registers`: the `plugin.yaml` `provides_tools` and `provides_hooks` (read with a minimal line parser, since PyYAML is not a dependency) equal the recorded names.
  - `test_register_opens_no_socket`: monkeypatch `asyncio.open_unix_connection` and `socket.socket` to raise. `register(_Ctx())` still succeeds, and `threading.active_count()` is unchanged.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Write `plugin.yaml` and `__init__.py`.**
- [ ] **Step 4: Run `tools/check.sh`**

  Expected: all tests pass, and `hermes plugins validate` reports no failure. The only allowed warnings are the raw `window.hermesDesktop` use and the two private imports named in Global Constraints. Ledger each warning line.

- [ ] **Step 5: A real gateway run in an isolated home.** This is a dev check, not a test.
  - Set up the home:
    - `HERMES_HOME=<scratchpad>/hermes-5a`;
    - `hermes plugins install file://$PWD --enable --no-deps` into that home only;
    - a model: the local `llama-server` setup from `spikes/soul-body/hermes/env.sh` if its model file is present; otherwise ledger "skipped: no local model" and go to Step 6.
  - Run the soul side:
    - `OTOMIME_SOUL_SOCKET=<short path>`;
    - `hermes gateway run` in the background;
    - a FakeMac script (`tests/fakemac.py` driven by a 20-line `tools/fake-mac.py`) sends one utterance, "What time is it? One sentence."
  - Expected:
    - FakeMac sees `hello`, then `status thinking`, then a `say`;
    - the gateway log has no `otomime` traceback.
  - Stop only the processes this step started, and delete the scratch home.
- [ ] **Step 6: Write `DEVICE-CHECKLIST.md` §I and the roadmap link.** The §I steps, for the owner, with Otomime for Mac running and Hermes on a ≥64K model:
  1. In the setup window, "Add to Hermes" installs the plugin into the profile Hermes Desktop uses. Then `hermes gateway restart`, and the Soul row says Linked.
  2. Two-finger tap, "what's on my calendar today" → Oto speaks Hermes's reply.
  3. Ask Hermes to delete a scratch folder → the phone shows Allow …? with Approve / Open on Mac / Skip. Skip → nothing deleted. Ask again → a new card. Approve → deleted.
  4. Leave a card unanswered for 4 minutes → it expires on the phone, and Hermes reports the command was not run.
  5. Open on Mac → Hermes Desktop comes forward. Record whether that session opened by itself or the pasted session id was needed; this settles findings §A's open-session item.
  6. `hermes cron create --deliver otomime:home --repeat 1 1m "Say good morning in one sentence."` → Oto speaks it (as a notify).
- [ ] **Step 7: Commit** (owner): leave uncommitted.
