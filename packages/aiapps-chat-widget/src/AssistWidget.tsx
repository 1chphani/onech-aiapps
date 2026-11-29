import { useEffect, useId, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Maximize2,
  MessageSquare,
  Minimize2,
  Moon,
  Send,
  Sun,
  UserCheck,
  X,
} from "lucide-react";
import {
  appendUserMessage,
  applyAguiEvent,
  createInitialChatState,
} from "./agui";
import { applyFocusFade, resolveEscapeAction } from "./focusFade";
import type {
  AguiEvent,
  OnechAssistConfig,
  SourceCitation,
  WidgetTheme,
} from "./types";

const DEMO_CITATION: SourceCitation = {
  id: "cit-sg-policy-4-2",
  title: "AP Vendor Payment Policy (SG)",
  section: "Section 4.2 · Wire fee waiver threshold",
  excerpt:
    "Wire fee waivers up to SGD 150 may be recommended automatically when vendor tier is Preferred; requests above SGD 150 require finance specialist approval.",
  confidence: 0.94,
  documentId: "DOC-AP-2026-042",
};

function runOfflineDemoStream(
  prompt: string,
  emit: (event: AguiEvent) => void,
): void {
  const messageId = `msg-${Date.now()}`;
  const lower = prompt.toLowerCase();
  emit({ type: "TEXT_MESSAGE_START", messageId, role: "assistant" });
  emit({
    type: "TOOL_CALL_START",
    messageId,
    toolCallId: `tool-${Date.now()}`,
    toolName: "knowledge_base_retrieve",
  });
  emit({
    type: "TOOL_CALL_RESULT",
    messageId,
    toolCallId: `tool-${Date.now()}`,
    summary: "Matched 1 verified policy document in ap-southeast-1.",
  });
  emit({
    type: "TEXT_MESSAGE_CONTENT",
    messageId,
    delta:
      "Based on the verified AP Vendor Payment Policy, standard requests within policy limits can proceed with source-backed guidance. ",
  });
  emit({
    type: "TEXT_MESSAGE_CONTENT",
    messageId,
    delta:
      "Inspect the citation below to verify the exact clause before taking action.",
  });
  emit({
    type: "CITATION",
    messageId,
    citation: DEMO_CITATION,
  });
  if (
    lower.includes("escalat") ||
    lower.includes("human") ||
    lower.includes("waiver") ||
    lower.includes("override")
  ) {
    emit({
      type: "HANDOFF_REQUIRED",
      reason:
        "Policy exception or fee override requires a finance specialist review before outbound action.",
      correlationId: "req_assist_9f21",
      queueName: "Finance Operations Desk",
    });
  }
  emit({ type: "TEXT_MESSAGE_END", messageId });
}

export interface AssistWidgetProps extends OnechAssistConfig {}

export function AssistWidget({
  brandName = "onech Assist",
  region = "ap-southeast-1",
  theme: initialTheme = "light",
  initialOpen = false,
  hostCanvasSelector,
  hostCanvasElement,
  onSendMessage,
}: AssistWidgetProps) {
  const [isOpen, setIsOpen] = useState(initialOpen);
  const [isExpanded, setIsExpanded] = useState(false);
  const [theme, setTheme] = useState<WidgetTheme>(initialTheme);
  const [chatState, setChatState] = useState(() => createInitialChatState());
  const [draftInput, setDraftInput] = useState("");
  const [expandedCitationId, setExpandedCitationId] = useState<string | null>(
    null,
  );
  const [handoffModalOpen, setHandoffModalOpen] = useState(false);
  const inputId = useId();
  const modalTitleId = useId();

  useEffect(() => {
    const resolvedTarget =
      hostCanvasElement ??
      (hostCanvasSelector && typeof document !== "undefined"
        ? document.querySelector<HTMLElement>(hostCanvasSelector)
        : null);

    applyFocusFade(resolvedTarget, isOpen);

    return () => {
      applyFocusFade(resolvedTarget, false);
    };
  }, [hostCanvasElement, hostCanvasSelector, isOpen]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      const action = resolveEscapeAction({
        handoffModalOpen,
        drawerOpen: isOpen,
      });
      if (action === "close_modal") {
        event.preventDefault();
        setHandoffModalOpen(false);
      } else if (action === "close_drawer") {
        event.preventDefault();
        setIsOpen(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [handoffModalOpen, isOpen]);

  const handleEmit = (event: AguiEvent) => {
    setChatState((prev) => applyAguiEvent(prev, event));
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = draftInput.trim();
    if (!trimmed || chatState.isStreaming) return;
    setDraftInput("");
    setChatState((prev) =>
      appendUserMessage(prev, `user-${Date.now()}`, trimmed),
    );
    if (onSendMessage) {
      await onSendMessage(trimmed, handleEmit);
    } else {
      runOfflineDemoStream(trimmed, handleEmit);
    }
  };

  const handleConfirmHandoff = () => {
    setChatState((prev) =>
      prev.handoff
        ? { ...prev, handoff: { ...prev.handoff, confirmed: true } }
        : prev,
    );
    setHandoffModalOpen(false);
  };

  return (
    <div className="oa-root" data-theme={theme}>
      {!isOpen && (
        <button
          type="button"
          className="sh-btn-primary oa-launcher"
          aria-expanded="false"
          aria-label={`Open ${brandName}`}
          onClick={() => setIsOpen(true)}
        >
          <MessageSquare size={16} strokeWidth={1.5} aria-hidden="true" />
          <span>{brandName}</span>
        </button>
      )}

      {isOpen && (
        <aside
          className="sh-card oa-drawer"
          data-expanded={isExpanded ? "true" : "false"}
          role="dialog"
          aria-label={`${brandName} assistant`}
          aria-modal="false"
        >
          <header className="oa-header">
            <div>
              <h2 className="oa-header-title">{brandName}</h2>
              <div className="oa-header-meta">
                Amazon Bedrock · {region}
              </div>
            </div>
            <div className="oa-header-actions">
              {chatState.isStreaming && (
                <span className="sh-badge oa-badge-streaming" role="status">
                  Streaming
                </span>
              )}
              <button
                type="button"
                className="sh-btn-outline oa-icon-btn"
                aria-label={
                  theme === "light"
                    ? "Switch to dark theme"
                    : "Switch to light theme"
                }
                onClick={() =>
                  setTheme((prev) => (prev === "light" ? "dark" : "light"))
                }
              >
                {theme === "light" ? (
                  <Moon size={15} strokeWidth={1.5} aria-hidden="true" />
                ) : (
                  <Sun size={15} strokeWidth={1.5} aria-hidden="true" />
                )}
              </button>
              <button
                type="button"
                className="sh-btn-outline oa-icon-btn"
                aria-label={
                  isExpanded ? "Collapse assistant width" : "Expand assistant width"
                }
                onClick={() => setIsExpanded((prev) => !prev)}
              >
                {isExpanded ? (
                  <Minimize2 size={15} strokeWidth={1.5} aria-hidden="true" />
                ) : (
                  <Maximize2 size={15} strokeWidth={1.5} aria-hidden="true" />
                )}
              </button>
              <button
                type="button"
                className="sh-btn-outline oa-icon-btn"
                aria-label="Close assistant"
                onClick={() => setIsOpen(false)}
              >
                <X size={15} strokeWidth={1.5} aria-hidden="true" />
              </button>
            </div>
          </header>

          <div
            className="oa-messages"
            role="log"
            aria-live="polite"
            aria-label="Conversation transcript"
          >
            {chatState.messages.length === 0 && (
              <div className="sh-subtle oa-message oa-message-assistant">
                <div className="oa-role-kicker">READY</div>
                Ask a policy or operational question to stream verified answers
                with source citations. Press Escape at any time to close.
              </div>
            )}

            {chatState.messages.map((message) => (
              <article
                key={message.id}
                className={`sh-subtle oa-message ${
                  message.role === "user"
                    ? "oa-message-user"
                    : "oa-message-assistant"
                }`}
              >
                <div className="oa-role-kicker">
                  {message.role === "user" ? "YOU" : brandName.toUpperCase()}
                </div>
                <div>{message.content}</div>

                {message.citations.length > 0 && (
                  <div className="oa-citations" aria-label="Source citations">
                    {message.citations.map((citation) => {
                      const expanded = expandedCitationId === citation.id;
                      return (
                        <button
                          key={citation.id}
                          type="button"
                          className="sh-chip oa-citation-chip"
                          aria-expanded={expanded}
                          onClick={() =>
                            setExpandedCitationId(expanded ? null : citation.id)
                          }
                        >
                          <BookOpen size={13} strokeWidth={1.5} aria-hidden="true" />
                          <span>{citation.title}</span>
                          <span className="oa-mono">
                            {Math.round(citation.confidence * 100)}%
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}

                {message.citations.map((citation) =>
                  expandedCitationId === citation.id ? (
                    <div
                      key={`${citation.id}-proof`}
                      className="sh-subtle oa-proof-box"
                      role="region"
                      aria-label={`Source proof for ${citation.title}`}
                    >
                      <div className="oa-role-kicker">
                        {citation.documentId} · {citation.section}
                      </div>
                      <p style={{ margin: "4px 0 0" }}>{citation.excerpt}</p>
                    </div>
                  ) : null,
                )}
              </article>
            ))}

            {chatState.error && (
              <div className="sh-notice oa-handoff-notice" role="alert">
                <strong>Request failed</strong>
                <span>{chatState.error.detail}</span>
                <span className="oa-mono">{chatState.error.correlationId}</span>
              </div>
            )}
          </div>

          {chatState.handoff?.required && (
            <div className="oa-handoff-wrap">
              <div className="sh-notice oa-handoff-notice" role="status">
                <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                  <AlertTriangle size={15} strokeWidth={1.5} aria-hidden="true" />
                  <strong>
                    {chatState.handoff.confirmed
                      ? `Handed off to ${chatState.handoff.queueName}`
                      : "Human specialist review recommended"}
                  </strong>
                </div>
                <span>{chatState.handoff.reason}</span>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "8px",
                  }}
                >
                  <span className="oa-mono">
                    {chatState.handoff.correlationId}
                  </span>
                  {!chatState.handoff.confirmed && (
                    <button
                      type="button"
                      className="sh-btn-outline oa-icon-btn"
                      onClick={() => setHandoffModalOpen(true)}
                    >
                      <UserCheck size={14} strokeWidth={1.5} aria-hidden="true" />
                      <span>Confirm handoff</span>
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          <form className="oa-composer" onSubmit={handleSubmit}>
            <label htmlFor={inputId} className="oa-role-kicker">
              MESSAGE
            </label>
            <div className="oa-composer-row">
              <input
                id={inputId}
                type="text"
                className="oa-input"
                value={draftInput}
                onChange={(event) => setDraftInput(event.target.value)}
                placeholder="Ask a question or request a policy check..."
              />
              <button
                type="submit"
                className="sh-btn-primary oa-send-btn"
                disabled={chatState.isStreaming || !draftInput.trim()}
                aria-label="Send message"
              >
                <Send size={15} strokeWidth={1.5} aria-hidden="true" />
              </button>
            </div>
          </form>
        </aside>
      )}

      {handoffModalOpen && chatState.handoff && (
        <div
          className="oa-modal-scrim"
          role="presentation"
          onClick={() => setHandoffModalOpen(false)}
        >
          <div
            className="sh-card oa-modal-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby={modalTitleId}
            onClick={(event) => event.stopPropagation()}
          >
            <div className="oa-role-kicker">HUMAN HANDOFF</div>
            <h3 id={modalTitleId} style={{ margin: "4px 0 8px" }}>
              Route conversation to {chatState.handoff.queueName}
            </h3>
            <p style={{ margin: "0 0 12px", fontSize: "0.875rem" }}>
              {chatState.handoff.reason}
            </p>
            <p className="oa-mono" style={{ margin: "0 0 16px", fontSize: "0.75rem" }}>
              Correlation ID: {chatState.handoff.correlationId}
            </p>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px" }}>
              <button
                type="button"
                className="sh-btn-outline oa-icon-btn"
                onClick={() => setHandoffModalOpen(false)}
              >
                Keep in assistant
              </button>
              <button
                type="button"
                className="sh-btn-primary oa-send-btn"
                onClick={handleConfirmHandoff}
              >
                Route to specialist
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
