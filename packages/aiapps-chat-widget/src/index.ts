export { AssistWidget, type AssistWidgetProps } from "./AssistWidget";
export {
  appendUserMessage,
  applyAguiEvent,
  createInitialChatState,
  parseAguiSseLine,
} from "./agui";
export {
  FOCUS_FADE_CLASS,
  FOCUS_FADE_FILTER,
  FOCUS_FADE_OPACITY_VAR,
  FOCUS_FADE_TRANSITION,
  applyFocusFade,
  computeFocusFadeState,
  resolveEscapeAction,
  type FocusFadeStyle,
  type FocusFadeTarget,
} from "./focusFade";
export {
  ONECH_ASSIST_TAG,
  buildShadowStylesheet,
  createShadowHost,
  mountOnechAssist,
  registerOnechAssistElement,
  scopeTokensForShadowHost,
  type CreatedShadowHost,
  type MountedOnechAssist,
  type ShadowHostLike,
} from "./shadowHost";
export type {
  AguiEvent,
  AssistChatState,
  ChatMessage,
  HandoffState,
  OnechAssistConfig,
  SourceCitation,
  ToolTraceEntry,
  WidgetTheme,
} from "./types";
