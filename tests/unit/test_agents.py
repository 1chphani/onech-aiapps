"""Unit tests for `onech.aiapps.agents` (`M15-AGENTS`)."""

from __future__ import annotations

from typing import Any

import pytest

from onech.aiapps.agents import (
    AgentLimits,
    ChatAnswer,
    Citation,
    ModelTurn,
    ToolCallRequest,
    ToolSpec,
    kb_tool,
    make_agent,
    serve_agui,
    sql_tool,
)
from onech.aiapps.auth import Principal
from onech.aiapps.errors import (
    AuthError,
    ExitCode,
    LoopDetectedError,
    PolicyViolationError,
    QuotaExceededError,
)


def _principal(tenant_id: str = "tenant-acme") -> Principal:
    return Principal(
        user_id="user-1",
        roles=("analyst",),
        tenant_id=tenant_id,
    )


def test_tool_spec_requires_valid_effect() -> None:
    """Every ToolSpec must declare effect in {read, write, outbound}; else PolicyViolationError (10)."""
    with pytest.raises(PolicyViolationError) as exc_info:
        ToolSpec(
            name="bad_tool",
            description="Missing effect",
            effect="",  # type: ignore[arg-type]
            handler=lambda principal, args: None,
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_AGENT_TOOL_EFFECT_REQUIRED"


@pytest.mark.parametrize("effect", ["write", "outbound"])
def test_untrusted_content_agent_rejects_write_and_outbound_tools(effect: str) -> None:
    """Untrusted-content agent MUST reject any write or outbound tool with exit 10."""
    tool = ToolSpec(
        name=f"do_{effect}",
        description=f"A {effect} tool",
        effect=effect,  # type: ignore[arg-type]
        handler=lambda principal, args: {"ok": True},
    )
    with pytest.raises(PolicyViolationError) as exc_info:
        make_agent(
            "untrusted-agent",
            [tool],
            prompt_key="chat.v1",
            admits_untrusted_content=True,
            has_hitl_gate=True,
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_AGENT_UNTRUSTED_TOOL_FORBIDDEN"


def test_outbound_tool_requires_hitl_gate() -> None:
    """Any agent holding an outbound tool MUST set has_hitl_gate=True."""
    outbound = ToolSpec(
        name="send_email",
        description="Send outbound email",
        effect="outbound",
        handler=lambda principal, args: {"sent": True},
    )
    with pytest.raises(PolicyViolationError) as exc_info:
        make_agent(
            "mailer",
            [outbound],
            prompt_key="mailer.v1",
            admits_untrusted_content=False,
            has_hitl_gate=False,
        )
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert exc_info.value.code == "ONECH_AGENT_OUTBOUND_REQUIRES_HITL"

    # With admits_untrusted_content=False and has_hitl_gate=True it succeeds
    allowed = make_agent(
        "mailer",
        [outbound],
        prompt_key="mailer.v1",
        admits_untrusted_content=False,
        has_hitl_gate=True,
    )
    assert allowed.has_hitl_gate is True


def test_agent_passes_principal_to_every_tool_and_emits_agui_events() -> None:
    """Runtime passes caller Principal to every tool and emits full AG-UI event stream + ChatAnswer."""
    seen_principals: list[Principal] = []

    def _lookup(principal: Principal, args: dict[str, Any]) -> dict[str, Any]:
        seen_principals.append(principal)
        return {
            "rows": [{"sku": args["sku"], "qty": 42}],
            "citations": [
                {"source_id": "inv-1", "title": "Inventory", "snippet": "SKU-9 qty 42"},
            ],
        }

    lookup_tool = ToolSpec(
        name="lookup_inventory",
        description="Read inventory count",
        effect="read",
        handler=_lookup,
    )

    def _model_step(
        turn: int,
        _messages: list[dict[str, Any]],
        _tools: tuple[ToolSpec, ...],
    ) -> ModelTurn:
        if turn == 1:
            return ModelTurn(
                tool_calls=[
                    ToolCallRequest(
                        tool_name="lookup_inventory",
                        arguments={"sku": "SKU-9"},
                    )
                ],
                cost_usd=0.01,
                input_tokens=100,
                output_tokens=20,
            )
        return ModelTurn(
            text="There are 42 units of SKU-9 in stock.",
            cost_usd=0.02,
            input_tokens=150,
            output_tokens=30,
            grounded=True,
        )

    agent = make_agent(
        "inventory-chat",
        [lookup_tool],
        prompt_key="inventory.v1",
        limits=AgentLimits(max_turns=5, max_tool_calls_per_turn=3, max_usd_per_session=0.50),
        model_step=_model_step,
    )
    principal = _principal("tenant-sg")
    events, answer = serve_agui(
        agent,
        principal,
        {"thread_id": "thr-1", "trace_id": "trc-1", "message": "How many SKU-9?"},
    )

    assert len(seen_principals) == 1
    assert seen_principals[0] == principal

    event_types = [ev.type for ev in events]
    assert event_types[0] == "RUN_STARTED"
    assert "TOOL_CALL_START" in event_types
    assert "TOOL_CALL_ARGS" in event_types
    assert "TOOL_CALL_RESULT" in event_types
    assert "TOOL_CALL_END" in event_types
    assert "TEXT_MESSAGE_CONTENT" in event_types
    assert event_types[-1] == "RUN_FINISHED"

    assert isinstance(answer, ChatAnswer)
    assert answer.thread_id == "thr-1"
    assert answer.trace_id == "trc-1"
    assert "42 units" in answer.answer
    assert answer.grounded is True
    assert len(answer.citations) == 1
    assert isinstance(answer.citations[0], Citation)
    assert answer.usage.turns == 2
    assert answer.usage.tool_calls == 1
    assert answer.usage.cost_usd == pytest.approx(0.03)


def test_agent_enforces_max_turns_tool_calls_budget_and_loop_detection() -> None:
    """Enforce max_turns, max_tool_calls_per_turn, max_usd_per_session, and loop detection."""
    read_tool = ToolSpec(
        name="echo",
        description="Read-only echo",
        effect="read",
        handler=lambda principal, args: {"echo": args},
    )
    principal = _principal()

    # 1. Loop detection on repeated (tool_name, args_hash)
    loop_agent = make_agent(
        "looper",
        [read_tool],
        prompt_key="loop.v1",
        model_step=lambda turn, _msgs, _tools: ModelTurn(
            tool_calls=[ToolCallRequest(tool_name="echo", arguments={"q": "same"})]
        ),
    )
    with pytest.raises(LoopDetectedError) as loop_exc:
        loop_agent.run(principal, "loop")
    assert loop_exc.value.exit_code == ExitCode.POLICY_CONFLICT

    # 2. Max tool calls per turn
    fanout_agent = make_agent(
        "fanout",
        [read_tool],
        prompt_key="fanout.v1",
        limits=AgentLimits(max_turns=3, max_tool_calls_per_turn=2, max_usd_per_session=0.50),
        model_step=lambda turn, _msgs, _tools: ModelTurn(
            tool_calls=[
                ToolCallRequest(tool_name="echo", arguments={"i": 1}),
                ToolCallRequest(tool_name="echo", arguments={"i": 2}),
                ToolCallRequest(tool_name="echo", arguments={"i": 3}),
            ]
        ),
    )
    with pytest.raises(QuotaExceededError) as fanout_exc:
        fanout_agent.run(principal, "fanout")
    assert fanout_exc.value.code == "ONECH_AGENT_TOOL_LIMIT_EXCEEDED"

    # 3. Max USD per session
    expensive_agent = make_agent(
        "expensive",
        [read_tool],
        prompt_key="cost.v1",
        limits=AgentLimits(max_turns=3, max_tool_calls_per_turn=2, max_usd_per_session=0.10),
        model_step=lambda turn, _msgs, _tools: ModelTurn(text="hi", cost_usd=0.25),
    )
    with pytest.raises(QuotaExceededError) as cost_exc:
        expensive_agent.run(principal, "spend")
    assert cost_exc.value.code == "ONECH_AGENT_BUDGET_EXCEEDED"

    # 4. Max turns exceeded (distinct args each turn so loop detector does not fire first)
    endless_agent = make_agent(
        "endless",
        [read_tool],
        prompt_key="turns.v1",
        limits=AgentLimits(max_turns=2, max_tool_calls_per_turn=2, max_usd_per_session=0.50),
        model_step=lambda turn, _msgs, _tools: ModelTurn(
            tool_calls=[ToolCallRequest(tool_name="echo", arguments={"turn": turn})]
        ),
    )
    with pytest.raises(QuotaExceededError) as turns_exc:
        endless_agent.run(principal, "never ends")
    assert turns_exc.value.code == "ONECH_AGENT_MAX_TURNS_EXCEEDED"


@pytest.mark.parametrize(
    "bad_sql",
    [
        "INSERT INTO public.orders VALUES (1)",
        "UPDATE public.orders SET total = 0",
        "DELETE FROM public.orders WHERE id = 1",
        "DROP TABLE public.orders",
        "ALTER TABLE public.orders ADD COLUMN x INT",
        "TRUNCATE public.orders",
        "GRANT ALL ON public.orders TO evil",
        "CREATE TABLE public.hack (id INT)",
        "SELECT * FROM public.orders; DROP TABLE public.orders",
        "SELECT * FROM private.secrets",
    ],
)
def test_sql_tool_rejects_non_readonly_and_disallowed_schemas(bad_sql: str) -> None:
    """sql_tool rejects DDL/DML, multi-statement SQL, and disallowed schemas with exit 10."""
    called = False

    def _exec(principal: Principal, sql: str) -> list[dict[str, Any]]:
        nonlocal called
        called = True
        return []

    tool = sql_tool(_exec, allowed_schemas=("public",))
    with pytest.raises(PolicyViolationError) as exc_info:
        tool.handler(_principal(), {"sql": bad_sql})
    assert exc_info.value.exit_code == ExitCode.POLICY_CONFLICT
    assert called is False


def test_sql_tool_allows_valid_select_and_with_queries() -> None:
    """sql_tool permits single-statement SELECT and WITH queries on allowed schemas."""
    captured: list[tuple[str, str]] = []

    def _exec(principal: Principal, sql: str) -> dict[str, Any]:
        captured.append((principal.tenant_id, sql))
        return {"rows": [{"cnt": 3}]}

    tool = sql_tool(_exec, allowed_schemas=("public", "analytics"))
    assert tool.effect == "read"

    res1 = tool.handler(_principal("t-1"), {"sql": "SELECT count(*) AS cnt FROM public.orders;"})
    res2 = tool.handler(
        _principal("t-1"),
        {"sql": "WITH top AS (SELECT id FROM analytics.sales) SELECT * FROM top"},
    )
    assert res1["rows"] == [{"cnt": 3}]
    assert res2["rows"] == [{"cnt": 3}]
    assert len(captured) == 2


def test_kb_tool_enforces_tenant_id_and_injects_acl_filter() -> None:
    """kb_tool requires non-empty tenant_id (AuthError 403) and overwrites tenant_id ACL filter."""
    captured: list[dict[str, Any]] = []

    def _retrieve(
        *,
        kb_id: str,
        query: str,
        filters: dict[str, Any],
        top_k: int,
    ) -> dict[str, Any]:
        captured.append({"kb_id": kb_id, "query": query, "filters": filters, "top_k": top_k})
        return {"passages": [{"text": "Grounded answer"}]}

    tool = kb_tool(_retrieve, kb_id="kb-website")
    assert tool.effect == "read"

    # Missing tenant_id -> AuthError 403
    with pytest.raises(AuthError) as auth_exc:
        tool.handler(_principal(tenant_id=""), {"query": "shipping policy"})
    assert auth_exc.value.http_status == 403

    # Caller tries to spoof tenant_id in filters -> overwritten with principal.tenant_id
    res = tool.handler(
        _principal(tenant_id="tenant-real"),
        {"query": "shipping policy", "filters": {"tenant_id": "tenant-other", "lang": "en"}},
    )
    assert res["passages"][0]["text"] == "Grounded answer"
    assert captured[0]["kb_id"] == "kb-website"
    assert captured[0]["filters"] == {"lang": "en", "tenant_id": "tenant-real"}


def test_sql_tool_blocks_quoted_comma_only_schema_and_select_into_bypasses() -> None:
    """Hardened sql_tool rejects quoted schemas, comma joins, FROM ONLY, SELECT INTO, and comment smuggling."""
    tool = sql_tool(lambda _p, _sql: {"rows": []}, allowed_schemas=("public",))
    for bad_sql in (
        'SELECT * FROM "private"."secrets"',
        'SELECT * FROM "pg_catalog".pg_shadow',
        "SELECT * FROM public.orders, private.secrets",
        "SELECT * FROM ONLY private.secrets",
        "SELECT * INTO public.evil FROM public.orders",
        "WITH x AS (DELETE FROM public.orders RETURNING *) SELECT * FROM x",
        "SELECT '/*' FROM public.orders; DELETE FROM public.orders; SELECT '*/' FROM public.orders",
    ):
        with pytest.raises(PolicyViolationError) as exc:
            tool.handler(_principal("t-1"), {"sql": bad_sql})
        assert exc.value.exit_code == ExitCode.POLICY_CONFLICT

    # Valid query containing comment-like text inside string literal must pass.
    res = tool.handler(
        _principal("t-1"),
        {"sql": "SELECT 'a -- b /* c */' AS note FROM public.orders"},
    )
    assert res == {"rows": []}


def test_outbound_tool_enforces_runtime_hitl_approval_and_proposer_ne_approver() -> None:
    """Outbound and requires_hitl tools require HitlApproval with proposer_id != approver_id at runtime."""
    from onech.aiapps.agents import HitlApproval

    called: list[str] = []
    send_tool = ToolSpec(
        name="send_email",
        description="Send outbound notification",
        effect="outbound",
        handler=lambda _p, args: (called.append(str(args.get("to", ""))), {"sent": True})[1],
        requires_hitl=True,
    )
    agent = make_agent(
        name="outbound-agent",
        tools=[send_tool],
        prompt_key="outbound-v1",
        admits_untrusted_content=False,
        has_hitl_gate=True,
    )

    def _step(turn: int, _msgs: list[dict[str, Any]], _tools: tuple[ToolSpec, ...]) -> ModelTurn:
        if turn == 1:
            return ModelTurn(
                tool_calls=[
                    ToolCallRequest(tool_name="send_email", arguments={"to": "cfo@acme.sg"})
                ]
            )
        return ModelTurn(text="Notification sent.")

    # Missing approval -> denied
    with pytest.raises(PolicyViolationError) as missing_exc:
        agent.run(_principal("t-1"), "Send notice", model_step=_step)
    assert missing_exc.value.code == "ONECH_AGENT_HITL_APPROVAL_REQUIRED"
    assert called == []

    # Self-approval (proposer == approver) -> denied
    with pytest.raises(PolicyViolationError) as self_exc:
        agent.run(
            _principal("t-1"),
            "Send notice",
            model_step=_step,
            hitl_approval=HitlApproval(proposer_id="alice", approver_id="alice", approved=True),
        )
    assert self_exc.value.code == "ONECH_AGENT_HITL_SELF_APPROVAL_FORBIDDEN"
    assert called == []

    # Distinct approver -> succeeds
    resp = agent.run(
        _principal("t-1"),
        "Send notice",
        model_step=_step,
        hitl_approval=HitlApproval(proposer_id="alice", approver_id="bob", approved=True),
    )
    assert resp.answer.answer == "Notification sent."
    assert called == ["cfo@acme.sg"]
