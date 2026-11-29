import type { AguiEvent, AssistChatState, ChatMessage } from "./types";

export function createInitialChatState(
  seedMessages: ChatMessage[] = [],
): AssistChatState {
  return {
    messages: seedMessages,
    isStreaming: false,
    handoff: null,
    error: null,
  };
}

export function appendUserMessage(
  state: AssistChatState,
  id: string,
  content: string,
  timestamp: string = new Date().toISOString(),
): AssistChatState {
  const userMessage: ChatMessage = {
    id,
    role: "user",
    content,
    streaming: false,
    citations: [],
    toolTraces: [],
    timestamp,
  };
  return {
    ...state,
    error: null,
    messages: [...state.messages, userMessage],
  };
}

export function applyAguiEvent(
  state: AssistChatState,
  event: AguiEvent,
  timestamp: string = new Date().toISOString(),
): AssistChatState {
  switch (event.type) {
    case "TEXT_MESSAGE_START": {
      const exists = state.messages.some((msg) => msg.id === event.messageId);
      if (exists) {
        return { ...state, isStreaming: true, error: null };
      }
      const nextMessage: ChatMessage = {
        id: event.messageId,
        role: event.role,
        content: "",
        streaming: true,
        citations: [],
        toolTraces: [],
        timestamp,
      };
      return {
        ...state,
        isStreaming: true,
        error: null,
        messages: [...state.messages, nextMessage],
      };
    }

    case "TEXT_MESSAGE_CONTENT": {
      const exists = state.messages.some((msg) => msg.id === event.messageId);
      const messages = exists
        ? state.messages.map((msg) =>
            msg.id === event.messageId
              ? { ...msg, content: msg.content + event.delta, streaming: true }
              : msg,
          )
        : [
            ...state.messages,
            {
              id: event.messageId,
              role: "assistant" as const,
              content: event.delta,
              streaming: true,
              citations: [],
              toolTraces: [],
              timestamp,
            },
          ];
      return {
        ...state,
        isStreaming: true,
        messages,
      };
    }

    case "TEXT_MESSAGE_END": {
      const messages = state.messages.map((msg) =>
        msg.id === event.messageId ? { ...msg, streaming: false } : msg,
      );
      const anyStreaming = messages.some((msg) => msg.streaming);
      return {
        ...state,
        isStreaming: anyStreaming,
        messages,
      };
    }

    case "TOOL_CALL_START": {
      const messages = state.messages.map((msg) =>
        msg.id === event.messageId
          ? {
              ...msg,
              toolTraces: [
                ...msg.toolTraces,
                {
                  id: event.toolCallId,
                  toolName: event.toolName,
                  status: "running" as const,
                },
              ],
            }
          : msg,
      );
      return { ...state, messages };
    }

    case "TOOL_CALL_RESULT": {
      const messages = state.messages.map((msg) =>
        msg.id === event.messageId
          ? {
              ...msg,
              toolTraces: msg.toolTraces.map((trace) =>
                trace.id === event.toolCallId
                  ? {
                      ...trace,
                      status: "completed" as const,
                      summary: event.summary,
                    }
                  : trace,
              ),
            }
          : msg,
      );
      return { ...state, messages };
    }

    case "CITATION": {
      const messages = state.messages.map((msg) => {
        if (msg.id !== event.messageId) return msg;
        if (msg.citations.some((item) => item.id === event.citation.id)) {
          return msg;
        }
        return {
          ...msg,
          citations: [...msg.citations, event.citation],
        };
      });
      return { ...state, messages };
    }

    case "HANDOFF_REQUIRED": {
      return {
        ...state,
        handoff: {
          required: true,
          reason: event.reason,
          correlationId: event.correlationId,
          queueName: event.queueName,
          confirmed: false,
        },
      };
    }

    case "RUN_ERROR": {
      return {
        ...state,
        isStreaming: false,
        error: {
          detail: event.detail,
          correlationId: event.correlationId,
        },
        messages: state.messages.map((msg) =>
          msg.streaming ? { ...msg, streaming: false } : msg,
        ),
      };
    }
  }
}

export function parseAguiSseLine(line: string): AguiEvent | null {
  const trimmed = line.trim();
  if (!trimmed.startsWith("data:")) {
    return null;
  }
  const payload = trimmed.slice(5).trim();
  if (!payload || payload === "[DONE]") {
    return null;
  }
  try {
    const parsed = JSON.parse(payload) as AguiEvent;
    if (typeof parsed === "object" && parsed !== null && "type" in parsed) {
      return parsed;
    }
    return null;
  } catch {
    return null;
  }
}
