# otomime-hermes

The `otomime` plugin for [Hermes Agent](https://hermes-agent.nousresearch.com): Hermes speaks, shows and asks through
Otomime, a small robot on your desk (an iPhone as its face). Hermes is the soul; Otomime is the body.

The plugin makes Otomime a Hermes messaging platform. What you say to Otomime reaches Hermes; Hermes's replies are
spoken; its approvals become cards on the phone; its work shows on Otomime's face; and it can use the Oto tools
(expressions, gestures, questions, followed browser tabs).

Otomime's face follows everything Hermes does, not only what you ask through Otomime: Hermes Desktop chats, cron
jobs, kanban tasks and terminal `hermes` sessions. Only the state crosses (thinking, working, needs you, done),
never the text. Terminal sessions run in their own process, so they pass the state to the gateway over a small
owner-only socket in the Hermes home.

## Install

Otomime for Mac sets this up for you ("Add to Hermes" in its setup window). By hand:

```
hermes plugins install oostindische/otomime-hermes --enable
hermes gateway restart
```

Otomime for Mac must be running: the plugin connects to it over a local socket and reconnects on its own.

## Status

Plan 5a (plumbing) is built: the platform, the Oto tools, approvals as cards, status, verified results and
"Open on Mac". The skills (morning brief, inbox, replies, handoff) come in plan 5b. The Desktop half uses Hermes
Desktop's window bridge to open a session, which `hermes plugins validate` warns about; if it is missing, "Open on
Mac" still brings Hermes forward with the session id copied.

## Develop

```
scripts/dev-env.sh    # a .venv on the Python inside Hermes Agent.app, with pytest
scripts/check.sh      # the tests, then `hermes plugins validate` in a throwaway Hermes home
```
