"""The `otomime` Hermes plugin: Otomime as a Hermes messaging platform, the Oto tools, and the hooks that show
Hermes's work on Otomime.

register() only registers: no socket, task or thread (Hermes gives it 10 s, and `hermes plugins validate` runs it).
Nothing from Hermes is imported at module level."""

PLATFORM = "otomime"
PLATFORM_HINT = (
    "You are speaking through Otomime, a small robot on the person's desk. Your replies are spoken aloud by an "
    "iPhone voice: answer in one to three short sentences, no lists, no links, no Markdown. Put long text (drafts, "
    "reports) in a document in this session and say that it is ready on the Mac."
)


def register(ctx) -> None:
    from .adapter import HOME_CHAT, OtomimeAdapter, current, socket_path
    from .hooks import register_hooks
    from .opener import open_session
    from .results import ACTION_RULES, Results
    from .tools import TOOL_SCHEMAS, TOOLSET, make_handler

    def post(frame: dict) -> None:
        adapter = current()
        if adapter is not None:
            adapter.post(frame)

    def link():
        adapter = current()
        return adapter.link if adapter is not None else None

    results = Results(ACTION_RULES, post)
    ctx.register_platform(
        name=PLATFORM,
        label="Otomime",
        adapter_factory=lambda cfg: OtomimeAdapter(cfg, opener=open_session, results=results),
        check_fn=lambda: True,
        validate_config=lambda cfg: True,
        is_connected=lambda cfg: True,
        # A home channel, or Hermes replies "No home channel is set… /sethome"; and Hermes's operational notices go
        # to send_private_notice, which Otomime never speaks.
        env_enablement_fn=lambda: {"socket": socket_path(), "notice_delivery": "private",
                                   "home_channel": {"chat_id": HOME_CHAT, "name": "Otomime"}},
        trusted_inbound=True,
        cron_deliver_env_var="OTOMIME_HOME_CHANNEL",
        pii_safe=True,
        max_message_length=0,
        emoji="🫧",
        platform_hint=PLATFORM_HINT,
        # Tool-progress bubbles ("💻 Running date") are chat-app chatter: Otomime would speak them as the answer.
        display_overrides={"tool_progress": "off"},
    )
    for name, schema in TOOL_SCHEMAS.items():
        ctx.register_tool(name=name, toolset=TOOLSET, schema=schema, handler=make_handler(name, link),
                          description=schema["description"], default_platforms=(PLATFORM,))
    register_hooks(ctx, results)
