"""Bounded agent runtime, read-only SQL/KB tools, and AG-UI event streaming (`M15-AGENTS`)."""

from __future__ import annotations

import hashlib
import inspect
import json
import re
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple, cast

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.auth.principal import Principal
from onech.aiapps.errors import (
    AuthError,
    ExitCode,
    LoopDetectedError,
    PolicyViolationError,
    QuotaExceededError,
)

__all__ = [
    "VALID_TOOL_EFFECTS",
    "AgentLimits",
    "AgentRunResult",
    "AguiEvent",
    "AguiResponse",
    "AguiRunInput",
    "BoundedAgent",
    "ChatAnswer",
    "ChatUsage",
    "Citation",
    "HitlApproval",
    "ModelStepFn",
    "ModelTurn",
    "ToolCallRequest",
    "ToolEffect",
    "ToolSpec",
    "kb_tool",
    "make_agent",
    "serve_agui",
    "sql_tool",
]

ToolEffect = Literal["read", "write", "outbound"]
VALID_TOOL_EFFECTS: frozenset[str] = frozenset({"read", "write", "outbound"})

_SQL_DOLLAR_TAG_RE = re.compile(r"\$[A-Za-z_0-9]*\$")
_SQL_FORBIDDEN_KEYWORDS_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|GRANT|REVOKE|CREATE|COPY|MERGE|CALL|EXECUTE|EXEC|VACUUM|INTO|LOCK)\b"
    r"|\bFOR\s+(?:NO\s+KEY\s+)?(?:UPDATE|SHARE)\b",
    re.IGNORECASE,
)
_SQL_START_RE = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)
_SQL_IDENT_PART = r'(?:"(?:""|[^"])+"|[a-zA-Z_][a-zA-Z0-9_$]*)'
_SQL_QUALIFIED_IDENT_RE = re.compile(rf"({_SQL_IDENT_PART})\s*\.\s*({_SQL_IDENT_PART})")
_SQL_CLAUSE_STOP_KEYWORDS: frozenset[str] = frozenset(
    {
        "WHERE",
        "GROUP",
        "ORDER",
        "LIMIT",
        "OFFSET",
        "HAVING",
        "UNION",
        "INTERSECT",
        "EXCEPT",
        "ON",
        "USING",
        "SET",
        "VALUES",
        "RETURNING",
        "WINDOW",
        "FETCH",
        "FOR",
    }
)


class HitlApproval(BaseModel):
    """Runtime HITL approval record enforcing proposer != approver before outbound/HITL tools."""

    model_config = ConfigDict(extra="forbid")

    proposer_id: str = Field(min_length=1)
    approver_id: str = Field(min_length=1)
    approved: bool = True
    review_id: str | None = None


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Declarative specification for an agent tool with mandatory effect classification."""

    name: str
    description: str
    effect: ToolEffect
    handler: Callable[..., Any]
    requires_hitl: bool = False

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise PolicyViolationError(
                "ToolSpec.name must be a non-empty string.",
                code="ONECH_AGENT_TOOL_INVALID",
                remediation="Provide a non-empty unique tool name.",
            )
        if self.effect not in VALID_TOOL_EFFECTS:
            raise PolicyViolationError(
                f"Tool {self.name!r} must declare a valid effect ({sorted(VALID_TOOL_EFFECTS)}); "
                f"got {self.effect!r}.",
                code="ONECH_AGENT_TOOL_EFFECT_REQUIRED",
                valid_values=sorted(VALID_TOOL_EFFECTS),
                remediation="Declare effect='read', 'write', or 'outbound' on every ToolSpec.",
            )
        if not callable(self.handler):
            raise PolicyViolationError(
                f"Tool {self.name!r} handler must be callable.",
                code="ONECH_AGENT_TOOL_INVALID",
                remediation="Pass a callable handler accepting Principal.",
            )


@dataclass(frozen=True, slots=True)
class AgentLimits:
    """Hard runtime bounds for a `BoundedAgent` session."""

    max_turns: int = 5
    max_tool_calls_per_turn: int = 3
    max_usd_per_session: float = 0.50

    def __post_init__(self) -> None:
        if self.max_turns < 1:
            raise PolicyViolationError(
                f"AgentLimits.max_turns must be >= 1; got {self.max_turns}.",
                code="ONECH_AGENT_LIMITS_INVALID",
                remediation="Set max_turns to a positive integer.",
            )
        if self.max_tool_calls_per_turn < 1:
            raise PolicyViolationError(
                f"AgentLimits.max_tool_calls_per_turn must be >= 1; "
                f"got {self.max_tool_calls_per_turn}.",
                code="ONECH_AGENT_LIMITS_INVALID",
                remediation="Set max_tool_calls_per_turn to a positive integer.",
            )
        if self.max_usd_per_session <= 0:
            raise PolicyViolationError(
                f"AgentLimits.max_usd_per_session must be > 0; got {self.max_usd_per_session}.",
                code="ONECH_AGENT_LIMITS_INVALID",
                remediation="Set max_usd_per_session to a positive USD budget.",
            )


class Citation(BaseModel):
    """Grounded source citation returned with a `ChatAnswer`."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    title: str = ""
    snippet: str = ""
    score: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ToolCallRequest(BaseModel):
    """Tool invocation requested by a model turn."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    call_id: str = ""


def _empty_tool_calls() -> list[ToolCallRequest]:
    return []


def _empty_citations() -> list[Citation]:
    return []


def _empty_messages() -> list[dict[str, Any]]:
    return []


class ModelTurn(BaseModel):
    """Structured output of a single model reasoning turn."""

    model_config = ConfigDict(extra="forbid")

    text: str = ""
    tool_calls: list[ToolCallRequest] = Field(default_factory=_empty_tool_calls)
    cost_usd: float = Field(default=0.0, ge=0.0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    citations: list[Citation] = Field(default_factory=_empty_citations)
    grounded: bool = True
    handoff: dict[str, Any] | None = None


class ChatUsage(BaseModel):
    """Aggregated token, cost, turn, and tool-call usage for an agent run."""

    model_config = ConfigDict(extra="forbid")

    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    turns: int = 0
    tool_calls: int = 0


class ChatAnswer(BaseModel):
    """Final grounded chat answer envelope returned by `serve_agui` and `BoundedAgent.run`."""

    model_config = ConfigDict(extra="forbid")

    thread_id: str
    trace_id: str
    answer: str
    citations: list[Citation] = Field(default_factory=_empty_citations)
    grounded: bool = True
    handoff: dict[str, Any] | None = None
    usage: ChatUsage = Field(default_factory=ChatUsage)


class AguiEvent(BaseModel):
    """Single AG-UI protocol event emitted during an agent run."""

    model_config = ConfigDict(extra="forbid")

    type: str
    thread_id: str
    run_id: str
    timestamp_ms: int
    payload: dict[str, Any] = Field(default_factory=dict)


class AguiRunInput(BaseModel):
    """Input envelope accepted by `serve_agui`."""

    model_config = ConfigDict(extra="allow")

    thread_id: str | None = None
    trace_id: str | None = None
    message: str | None = None
    messages: list[dict[str, Any]] = Field(default_factory=_empty_messages)


class AguiResponse(NamedTuple):
    """Return value of `serve_agui`: `(events, answer)`."""

    events: list[AguiEvent]
    answer: ChatAnswer


AgentRunResult = AguiResponse

ModelStepFn = Callable[
    [int, list[dict[str, Any]], tuple[ToolSpec, ...]],
    ModelTurn | dict[str, Any],
]


def _now_ms() -> int:
    return int(time.time() * 1000)


def _hash_tool_args(arguments: dict[str, Any]) -> str:
    canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _invoke_tool(
    tool: ToolSpec,
    principal: Principal,
    arguments: dict[str, Any],
) -> Any:
    """Invoke a tool handler, always passing `principal` as the first argument."""
    sig = inspect.signature(tool.handler)
    params = list(sig.parameters.values())
    has_var_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params)
    # Remove the leading `principal` parameter to inspect the remaining signature.
    rest = params[1:] if params else []
    if has_var_kw:
        return tool.handler(principal, **arguments)
    if len(rest) == 1 and rest[0].name in {"args", "arguments", "params", "payload"}:
        return tool.handler(principal, arguments)
    if rest and all(k in {p.name for p in rest} for k in arguments):
        return tool.handler(principal, **arguments)
    return tool.handler(principal, arguments)


def _default_model_step(
    prompt_key: str,
) -> ModelStepFn:
    """Offline deterministic single-turn model step used when no LLM step is injected."""

    def _step(
        _turn: int,
        messages: list[dict[str, Any]],
        _tools: tuple[ToolSpec, ...],
    ) -> ModelTurn:
        last_user = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                last_user = str(msg.get("content", ""))
                break
        return ModelTurn(
            text=f"[{prompt_key}] {last_user}".strip(),
            cost_usd=0.0,
            input_tokens=0,
            output_tokens=0,
            grounded=True,
        )

    return _step


class BoundedAgent:
    """Agent runtime enforcing authority invariants, turn/tool/cost caps, and loop detection."""

    def __init__(
        self,
        *,
        name: str,
        tools: tuple[ToolSpec, ...],
        prompt_key: str,
        limits: AgentLimits,
        admits_untrusted_content: bool,
        has_hitl_gate: bool,
        model_step: ModelStepFn | None = None,
    ) -> None:
        if admits_untrusted_content:
            forbidden = [t.name for t in tools if t.effect in {"write", "outbound"}]
            if forbidden:
                raise PolicyViolationError(
                    f"Agent {name!r} admits untrusted content and cannot hold write/outbound tools: "
                    f"{forbidden}.",
                    code="ONECH_AGENT_UNTRUSTED_TOOL_FORBIDDEN",
                    exit_code=ExitCode.POLICY_CONFLICT,
                    remediation=(
                        "Remove write/outbound tools from untrusted-content agents or isolate "
                        "untrusted parsing into a zero-tool / read-only agent."
                    ),
                )

        outbound_tools = [t.name for t in tools if t.effect == "outbound"]
        if outbound_tools and not has_hitl_gate:
            raise PolicyViolationError(
                f"Agent {name!r} declares outbound tools {outbound_tools} without a HITL gate.",
                code="ONECH_AGENT_OUTBOUND_REQUIRES_HITL",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Set has_hitl_gate=True and enforce proposer != approver review.",
            )

        self.name = name
        self.tools = tools
        self.prompt_key = prompt_key
        self.limits = limits
        self.admits_untrusted_content = admits_untrusted_content
        self.has_hitl_gate = has_hitl_gate
        self._model_step = model_step
        self._tools_by_name: dict[str, ToolSpec] = {t.name: t for t in tools}

    @staticmethod
    def _enforce_hitl_approval(
        tool: ToolSpec,
        call_args: dict[str, Any],
        run_approval: HitlApproval | dict[str, Any] | None,
    ) -> None:
        if tool.effect != "outbound" and not tool.requires_hitl:
            return

        raw_approval = call_args.get("hitl_approval", run_approval)
        if raw_approval is None:
            raise PolicyViolationError(
                f"Tool {tool.name!r} (effect={tool.effect!r}, requires_hitl={tool.requires_hitl}) "
                "cannot execute without an approved HitlApproval record.",
                code="ONECH_AGENT_HITL_APPROVAL_REQUIRED",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation=(
                    "Supply a HitlApproval(proposer_id=..., approver_id=..., approved=True) "
                    "with proposer_id != approver_id before invoking outbound/HITL tools."
                ),
            )

        approval = (
            raw_approval
            if isinstance(raw_approval, HitlApproval)
            else HitlApproval.model_validate(raw_approval)
        )
        if not approval.approved:
            raise PolicyViolationError(
                f"Tool {tool.name!r} execution denied: HITL approval is not approved.",
                code="ONECH_AGENT_HITL_APPROVAL_DENIED",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Obtain an approved HITL review before executing this tool.",
            )
        if approval.proposer_id.strip() == approval.approver_id.strip():
            raise PolicyViolationError(
                f"Tool {tool.name!r} execution denied: proposer_id and approver_id must differ "
                f"(got {approval.proposer_id!r}).",
                code="ONECH_AGENT_HITL_SELF_APPROVAL_FORBIDDEN",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="A different reviewer must approve the HITL request (proposer != approver).",
            )

    def run(
        self,
        principal: Principal,
        user_message: str,
        *,
        thread_id: str | None = None,
        trace_id: str | None = None,
        model_step: ModelStepFn | None = None,
        hitl_approval: HitlApproval | dict[str, Any] | None = None,
    ) -> AguiResponse:
        """Execute a bounded agent session on behalf of `principal`."""
        resolved_thread_id = thread_id or f"thr-{uuid.uuid4().hex[:12]}"
        resolved_trace_id = trace_id or f"trc-{uuid.uuid4().hex[:12]}"
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        step_fn = model_step or self._model_step or _default_model_step(self.prompt_key)

        events: list[AguiEvent] = [
            AguiEvent(
                type="RUN_STARTED",
                thread_id=resolved_thread_id,
                run_id=run_id,
                timestamp_ms=_now_ms(),
                payload={
                    "agent": self.name,
                    "prompt_key": self.prompt_key,
                    "trace_id": resolved_trace_id,
                    "tenant_id": principal.tenant_id,
                },
            )
        ]

        messages: list[dict[str, Any]] = [{"role": "user", "content": user_message}]
        seen_calls: set[tuple[str, str]] = set()
        total_cost_usd = 0.0
        total_input_tokens = 0
        total_output_tokens = 0
        total_tool_calls = 0
        collected_citations: list[Citation] = []

        for turn_idx in range(1, self.limits.max_turns + 1):
            raw_turn = step_fn(turn_idx, list(messages), self.tools)
            turn = (
                raw_turn if isinstance(raw_turn, ModelTurn) else ModelTurn.model_validate(raw_turn)
            )

            total_cost_usd += turn.cost_usd
            total_input_tokens += turn.input_tokens
            total_output_tokens += turn.output_tokens
            collected_citations.extend(turn.citations)

            if total_cost_usd > self.limits.max_usd_per_session:
                raise QuotaExceededError(
                    f"Agent {self.name!r} exceeded max_usd_per_session "
                    f"({total_cost_usd:.4f} > {self.limits.max_usd_per_session:.4f}).",
                    code="ONECH_AGENT_BUDGET_EXCEEDED",
                    remediation="Reduce session scope or increase AgentLimits.max_usd_per_session.",
                )

            if turn.tool_calls:
                if len(turn.tool_calls) > self.limits.max_tool_calls_per_turn:
                    raise QuotaExceededError(
                        f"Agent {self.name!r} requested {len(turn.tool_calls)} tool calls in "
                        f"turn {turn_idx}, exceeding max_tool_calls_per_turn "
                        f"({self.limits.max_tool_calls_per_turn}).",
                        code="ONECH_AGENT_TOOL_LIMIT_EXCEEDED",
                        remediation="Reduce tool fan-out per turn.",
                    )

                for call_idx, call in enumerate(turn.tool_calls, start=1):
                    tool = self._tools_by_name.get(call.tool_name)
                    if tool is None:
                        raise PolicyViolationError(
                            f"Agent {self.name!r} attempted to invoke undeclared tool "
                            f"{call.tool_name!r}.",
                            code="ONECH_AGENT_TOOL_NOT_REGISTERED",
                            valid_values=sorted(self._tools_by_name),
                            remediation="Register the tool in make_agent() before invoking it.",
                        )

                    self._enforce_hitl_approval(tool, call.arguments, hitl_approval)

                    args_hash = _hash_tool_args(call.arguments)
                    call_sig = (call.tool_name, args_hash)
                    if call_sig in seen_calls:
                        raise LoopDetectedError(
                            f"Agent {self.name!r} repeated tool call "
                            f"({call.tool_name!r}, {args_hash[:12]}) in the same session.",
                            code="ONECH_AGENT_LOOP_DETECTED",
                            remediation="Break the repeated tool call cycle.",
                        )
                    seen_calls.add(call_sig)

                    call_id = call.call_id or f"tc-{turn_idx}-{call_idx}"
                    events.append(
                        AguiEvent(
                            type="TOOL_CALL_START",
                            thread_id=resolved_thread_id,
                            run_id=run_id,
                            timestamp_ms=_now_ms(),
                            payload={
                                "tool_call_id": call_id,
                                "tool_name": call.tool_name,
                                "effect": tool.effect,
                            },
                        )
                    )
                    events.append(
                        AguiEvent(
                            type="TOOL_CALL_ARGS",
                            thread_id=resolved_thread_id,
                            run_id=run_id,
                            timestamp_ms=_now_ms(),
                            payload={
                                "tool_call_id": call_id,
                                "tool_name": call.tool_name,
                                "arguments": call.arguments,
                            },
                        )
                    )

                    result = _invoke_tool(tool, principal, call.arguments)
                    total_tool_calls += 1

                    if isinstance(result, dict):
                        result_dict = cast(dict[str, Any], result)
                        raw_citations = result_dict.get("citations")
                        if isinstance(raw_citations, list):
                            for item in cast(list[Any], raw_citations):
                                if isinstance(item, Citation):
                                    collected_citations.append(item)
                                elif isinstance(item, dict):
                                    collected_citations.append(Citation.model_validate(item))

                    events.append(
                        AguiEvent(
                            type="TOOL_CALL_RESULT",
                            thread_id=resolved_thread_id,
                            run_id=run_id,
                            timestamp_ms=_now_ms(),
                            payload={
                                "tool_call_id": call_id,
                                "tool_name": call.tool_name,
                                "result": result,
                            },
                        )
                    )
                    events.append(
                        AguiEvent(
                            type="TOOL_CALL_END",
                            thread_id=resolved_thread_id,
                            run_id=run_id,
                            timestamp_ms=_now_ms(),
                            payload={
                                "tool_call_id": call_id,
                                "tool_name": call.tool_name,
                            },
                        )
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "tool_name": call.tool_name,
                            "content": result,
                        }
                    )
                continue

            # Final turn with answer text
            events.append(
                AguiEvent(
                    type="TEXT_MESSAGE_CONTENT",
                    thread_id=resolved_thread_id,
                    run_id=run_id,
                    timestamp_ms=_now_ms(),
                    payload={"delta": turn.text},
                )
            )
            usage = ChatUsage(
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                cost_usd=round(total_cost_usd, 6),
                turns=turn_idx,
                tool_calls=total_tool_calls,
            )
            answer = ChatAnswer(
                thread_id=resolved_thread_id,
                trace_id=resolved_trace_id,
                answer=turn.text,
                citations=collected_citations,
                grounded=turn.grounded,
                handoff=turn.handoff,
                usage=usage,
            )
            events.append(
                AguiEvent(
                    type="RUN_FINISHED",
                    thread_id=resolved_thread_id,
                    run_id=run_id,
                    timestamp_ms=_now_ms(),
                    payload={
                        "trace_id": resolved_trace_id,
                        "turns": turn_idx,
                        "tool_calls": total_tool_calls,
                    },
                )
            )
            return AguiResponse(events=events, answer=answer)

        raise QuotaExceededError(
            f"Agent {self.name!r} exhausted max_turns ({self.limits.max_turns}) "
            "without producing a final answer.",
            code="ONECH_AGENT_MAX_TURNS_EXCEEDED",
            remediation="Resolve tool calls within AgentLimits.max_turns.",
        )


def make_agent(
    name: str,
    tools: Sequence[ToolSpec],
    *,
    prompt_key: str,
    limits: AgentLimits | None = None,
    admits_untrusted_content: bool = True,
    has_hitl_gate: bool = False,
    model_step: ModelStepFn | None = None,
) -> BoundedAgent:
    """Construct a `BoundedAgent` enforcing untrusted-content and outbound-HITL invariants."""
    if not name or not name.strip():
        raise PolicyViolationError(
            "Agent name must be a non-empty string.",
            code="ONECH_AGENT_INVALID",
        )
    if not prompt_key or not prompt_key.strip():
        raise PolicyViolationError(
            "Agent prompt_key must be a non-empty string.",
            code="ONECH_AGENT_INVALID",
        )

    tool_tuple = tuple(tools)
    seen_names: set[str] = set()
    for tool in tool_tuple:
        if tool.effect not in VALID_TOOL_EFFECTS:
            raise PolicyViolationError(
                f"Tool {tool.name!r} has invalid effect {tool.effect!r}.",
                code="ONECH_AGENT_TOOL_EFFECT_REQUIRED",
                valid_values=sorted(VALID_TOOL_EFFECTS),
            )
        if tool.name in seen_names:
            raise PolicyViolationError(
                f"Duplicate tool name {tool.name!r} in agent {name!r}.",
                code="ONECH_AGENT_DUPLICATE_TOOL",
            )
        seen_names.add(tool.name)

    if admits_untrusted_content:
        forbidden = [t.name for t in tool_tuple if t.effect in {"write", "outbound"}]
        if forbidden:
            raise PolicyViolationError(
                f"Agent {name!r} admits untrusted content and cannot hold write/outbound tools: "
                f"{forbidden}.",
                code="ONECH_AGENT_UNTRUSTED_TOOL_FORBIDDEN",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation=(
                    "Remove write/outbound tools from untrusted-content agents or isolate "
                    "untrusted parsing into a zero-tool / read-only agent."
                ),
            )

    outbound_tools = [t.name for t in tool_tuple if t.effect == "outbound"]
    if outbound_tools and not has_hitl_gate:
        raise PolicyViolationError(
            f"Agent {name!r} declares outbound tools {outbound_tools} without a HITL gate.",
            code="ONECH_AGENT_OUTBOUND_REQUIRES_HITL",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Set has_hitl_gate=True and enforce proposer != approver review.",
        )

    return BoundedAgent(
        name=name,
        tools=tool_tuple,
        prompt_key=prompt_key,
        limits=limits if limits is not None else AgentLimits(),
        admits_untrusted_content=admits_untrusted_content,
        has_hitl_gate=has_hitl_gate,
        model_step=model_step,
    )


def _strip_ident_quotes(ident: str) -> str:
    if len(ident) >= 2 and ident[0] == '"' and ident[-1] == '"':
        return ident[1:-1].replace('""', '"')
    return ident


def _scan_sql_code_only(sql: str) -> str:
    """Single-pass SQL scanner stripping comments and masking string/dollar-quoted literals."""
    out: list[str] = []
    n = len(sql)
    i = 0
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        # Line comment: -- ... \n
        if ch == "-" and nxt == "-":
            i += 2
            while i < n and sql[i] != "\n":
                i += 1
            out.append(" ")
            continue

        # Block comment (supports PostgreSQL nested /* /* ... */ */)
        if ch == "/" and nxt == "*":
            depth = 1
            i += 2
            while i < n and depth > 0:
                if i + 1 < n and sql[i] == "/" and sql[i + 1] == "*":
                    depth += 1
                    i += 2
                elif i + 1 < n and sql[i] == "*" and sql[i + 1] == "/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            if depth > 0:
                raise PolicyViolationError(
                    "SQL query contains an unterminated block comment.",
                    code="ONECH_SQL_MALFORMED",
                    exit_code=ExitCode.POLICY_CONFLICT,
                )
            out.append(" ")
            continue

        # Double-quoted identifier (preserve verbatim so schema checks inspect it)
        if ch == '"':
            start = i
            i += 1
            closed = False
            while i < n:
                if sql[i] == '"':
                    if i + 1 < n and sql[i + 1] == '"':
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise PolicyViolationError(
                    "SQL query contains an unterminated quoted identifier.",
                    code="ONECH_SQL_MALFORMED",
                    exit_code=ExitCode.POLICY_CONFLICT,
                )
            out.append(sql[start:i])
            continue

        # Single-quoted string literal (mask to '')
        if ch == "'":
            i += 1
            closed = False
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise PolicyViolationError(
                    "SQL query contains an unterminated string literal.",
                    code="ONECH_SQL_MALFORMED",
                    exit_code=ExitCode.POLICY_CONFLICT,
                )
            out.append("''")
            continue

        # PostgreSQL dollar-quoted literal ($tag$...$tag$)
        if ch == "$":
            m = _SQL_DOLLAR_TAG_RE.match(sql, i)
            if m is not None:
                tag = m.group(0)
                end_idx = sql.find(tag, m.end())
                if end_idx == -1:
                    raise PolicyViolationError(
                        "SQL query contains an unterminated dollar-quoted literal.",
                        code="ONECH_SQL_MALFORMED",
                        exit_code=ExitCode.POLICY_CONFLICT,
                    )
                i = end_idx + len(tag)
                out.append("''")
                continue

        out.append(ch)
        i += 1

    return "".join(out).strip()


_SQL_TABLE_CLAUSE_TOKEN_RE = re.compile(r'("(?:\"\"|[^"])+"|[a-zA-Z_][a-zA-Z0-9_$]*|[.,()])')


def _extract_table_schemas(normalized_sql: str) -> list[str]:
    """Extract all schema names from qualified `schema.table` references in FROM/JOIN clauses.

    Handles double-quoted identifiers (`"private"."secrets"`), comma-separated FROM lists
    (`FROM public.orders, private.secrets`), and `FROM ONLY private.secrets`.
    """
    tokens = _SQL_TABLE_CLAUSE_TOKEN_RE.findall(normalized_sql)
    schemas: list[str] = []
    in_table_clause = False
    paren_depth = 0
    clause_paren_depth = 0
    idx = 0
    total = len(tokens)

    while idx < total:
        tok = tokens[idx]
        upper = tok.upper() if not tok.startswith('"') else ""

        if tok == "(":
            paren_depth += 1
            idx += 1
            continue
        if tok == ")":
            paren_depth = max(0, paren_depth - 1)
            if in_table_clause and paren_depth < clause_paren_depth:
                in_table_clause = False
            idx += 1
            continue

        if upper in {"FROM", "JOIN"}:
            in_table_clause = True
            clause_paren_depth = paren_depth
            idx += 1
            continue

        if (
            in_table_clause
            and paren_depth == clause_paren_depth
            and upper in _SQL_CLAUSE_STOP_KEYWORDS
        ):
            in_table_clause = False
            idx += 1
            continue

        if (
            in_table_clause
            and paren_depth == clause_paren_depth
            and idx + 2 < total
            and tokens[idx + 1] == "."
            and tokens[idx + 2] not in {".", ",", "(", ")"}
        ):
            schemas.append(_strip_ident_quotes(tok).lower())
            idx += 3
            continue

        idx += 1

    return schemas


def _validate_read_only_sql(sql: str, *, allowed_schemas: tuple[str, ...]) -> str:
    """Validate that `sql` is a single read-only SELECT/WITH statement on allowed schemas."""
    if not sql.strip():
        raise PolicyViolationError(
            "SQL query must be a non-empty string.",
            code="ONECH_SQL_EMPTY",
            exit_code=ExitCode.POLICY_CONFLICT,
        )

    scrubbed = _scan_sql_code_only(sql)
    if not scrubbed:
        raise PolicyViolationError(
            "SQL query contains only comments.",
            code="ONECH_SQL_EMPTY",
            exit_code=ExitCode.POLICY_CONFLICT,
        )

    # Strip at most one trailing semicolon, then forbid any remaining semicolons (multi-statement).
    normalized = scrubbed[:-1].rstrip() if scrubbed.endswith(";") else scrubbed
    if ";" in normalized:
        raise PolicyViolationError(
            "Multi-statement SQL is forbidden in read-only sql_tool.",
            code="ONECH_SQL_MULTI_STATEMENT_FORBIDDEN",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Submit a single SELECT or WITH query without embedded semicolons.",
        )

    if not _SQL_START_RE.match(normalized):
        raise PolicyViolationError(
            "Only SELECT or WITH read-only queries are permitted in sql_tool.",
            code="ONECH_SQL_READ_ONLY_VIOLATION",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Rewrite the query as a read-only SELECT or WITH statement.",
        )

    forbidden_match = _SQL_FORBIDDEN_KEYWORDS_RE.search(normalized)
    if forbidden_match is not None:
        keyword = forbidden_match.group(0).upper()
        raise PolicyViolationError(
            f"Forbidden SQL keyword {keyword!r} detected in read-only sql_tool.",
            code="ONECH_SQL_READ_ONLY_VIOLATION",
            exit_code=ExitCode.POLICY_CONFLICT,
            remediation="Remove DDL/DML/DCL statements; only SELECT/WITH queries are allowed.",
        )

    allowed_lower = {s.lower() for s in allowed_schemas}
    for schema_name in _extract_table_schemas(normalized):
        if schema_name not in allowed_lower:
            raise PolicyViolationError(
                f"Schema {schema_name!r} is not in allowed_schemas {sorted(allowed_lower)}.",
                code="ONECH_SQL_SCHEMA_FORBIDDEN",
                exit_code=ExitCode.POLICY_CONFLICT,
                valid_values=sorted(allowed_lower),
                remediation="Query only schemas explicitly allowed in sql_tool(allowed_schemas=...).",
            )

    return sql.strip()


def sql_tool(
    executor: Callable[..., Any],
    *,
    allowed_schemas: tuple[str, ...] = ("public",),
    name: str = "sql_query",
    description: str = "Execute a read-only SELECT/WITH SQL query against allowed schemas.",
) -> ToolSpec:
    """Create a read-only SQL `ToolSpec` that rejects DDL/DML/multi-statement queries."""
    schemas_tuple = tuple(allowed_schemas)
    exec_sig = inspect.signature(executor)
    exec_params = list(exec_sig.parameters.values())

    def _handler(principal: Principal, args: dict[str, Any]) -> Any:
        sql = str(args.get("sql", ""))
        params = args.get("params")
        cleaned_sql = _validate_read_only_sql(sql, allowed_schemas=schemas_tuple)
        if len(exec_params) >= 3 or any(
            p.kind is inspect.Parameter.VAR_POSITIONAL for p in exec_params
        ):
            return executor(principal, cleaned_sql, params)
        return executor(principal, cleaned_sql)

    return ToolSpec(
        name=name,
        description=description,
        effect="read",
        handler=_handler,
        requires_hitl=False,
    )


def kb_tool(
    retriever: Callable[..., Any],
    *,
    kb_id: str,
    name: str = "kb_retrieve",
    description: str = "Retrieve tenant-scoped grounded passages from a knowledge base.",
) -> ToolSpec:
    """Create a read-only knowledge base `ToolSpec` with mandatory `tenant_id` ACL injection."""
    if not kb_id or not kb_id.strip():
        raise PolicyViolationError(
            "kb_tool requires a non-empty kb_id.",
            code="ONECH_KB_INVALID",
            exit_code=ExitCode.POLICY_CONFLICT,
        )

    def _handler(principal: Principal, args: dict[str, Any]) -> Any:
        tenant_id = (principal.tenant_id or "").strip()
        if not tenant_id:
            raise AuthError(
                "Knowledge base retrieval requires a non-empty principal.tenant_id.",
                code="ONECH_KB_TENANT_REQUIRED",
                http_status=403,
                remediation="Authenticate with a tenant-scoped JWT before querying the KB.",
            )
        query = str(args.get("query", "")).strip()
        top_k = int(args.get("top_k", 5))
        if top_k < 1 or top_k > 100:
            raise PolicyViolationError(
                f"kb_tool top_k must be between 1 and 100; got {top_k}.",
                code="ONECH_KB_TOP_K_INVALID",
                exit_code=ExitCode.POLICY_CONFLICT,
            )
        caller_filters = dict(args.get("filters") or {})
        # Mandatory tenant ACL filter — always overrides any caller-supplied tenant_id.
        acl_filters: dict[str, Any] = {**caller_filters, "tenant_id": tenant_id}
        return retriever(
            kb_id=kb_id,
            query=query,
            filters=acl_filters,
            top_k=top_k,
        )

    return ToolSpec(
        name=name,
        description=description,
        effect="read",
        handler=_handler,
        requires_hitl=False,
    )


def serve_agui(
    agent: BoundedAgent,
    principal: Principal,
    run_input: AguiRunInput | dict[str, Any],
    *,
    model_step: ModelStepFn | None = None,
) -> AguiResponse:
    """Execute `agent` for an AG-UI run input and return `(events, ChatAnswer)`."""
    parsed = (
        run_input if isinstance(run_input, AguiRunInput) else AguiRunInput.model_validate(run_input)
    )
    user_message = parsed.message
    if user_message is None:
        for msg in reversed(parsed.messages):
            if msg.get("role") == "user":
                user_message = str(msg.get("content", ""))
                break
    if user_message is None:
        user_message = ""

    return agent.run(
        principal,
        user_message,
        thread_id=parsed.thread_id,
        trace_id=parsed.trace_id,
        model_step=model_step,
    )
