export type WidgetTheme = "light" | "dark";

export interface SourceCitation {
  id: string;
  title: string;
  section: string;
  excerpt: string;
  confidence: number;
  documentId: string;
}

export interface ToolTraceEntry {
  id: string;
  toolName: string;
  status: "running" | "completed";
  summary?: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming: boolean;
  citations: SourceCitation[];
  toolTraces: ToolTraceEntry[];
  timestamp: string;
}

export interface HandoffState {
  required: boolean;
  reason: string;
  correlationId: string;
  queueName: string;
  confirmed: boolean;
}

export type AguiEvent =
  | { type: "TEXT_MESSAGE_START"; messageId: string; role: "assistant" }
  | { type: "TEXT_MESSAGE_CONTENT"; messageId: string; delta: string }
  | { type: "TEXT_MESSAGE_END"; messageId: string }
  | { type: "TOOL_CALL_START"; messageId: string; toolCallId: string; toolName: string }
  | {
      type: "TOOL_CALL_RESULT";
      messageId: string;
      toolCallId: string;
      summary: string;
    }
  | { type: "CITATION"; messageId: string; citation: SourceCitation }
  | {
      type: "HANDOFF_REQUIRED";
      reason: string;
      correlationId: string;
      queueName: string;
    }
  | { type: "RUN_ERROR"; detail: string; correlationId: string };

export interface AssistChatState {
  messages: ChatMessage[];
  isStreaming: boolean;
  handoff: HandoffState | null;
  error: { detail: string; correlationId: string } | null;
}

export interface OnechAssistConfig {
  brandName?: string;
  region?: string;
  theme?: WidgetTheme;
  initialOpen?: boolean;
  hostCanvasSelector?: string;
  hostCanvasElement?: HTMLElement | null;
  onSendMessage?: (
    prompt: string,
    emit: (event: AguiEvent) => void,
  ) => void | Promise<void>;
}
