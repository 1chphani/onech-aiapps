import { describe, expect, it, vi } from "vitest";
import {
  FOCUS_FADE_CLASS,
  FOCUS_FADE_FILTER,
  FOCUS_FADE_OPACITY_VAR,
  FOCUS_FADE_TRANSITION,
  appendUserMessage,
  applyAguiEvent,
  applyFocusFade,
  buildShadowStylesheet,
  computeFocusFadeState,
  createInitialChatState,
  createShadowHost,
  parseAguiSseLine,
  resolveEscapeAction,
  scopeTokensForShadowHost,
  type FocusFadeTarget,
  type ShadowHostLike,
} from "../index";

function createMockCanvasTarget() {
  const classes = new Set<string>();
  const attrs = new Map<string, string>();
  const target: FocusFadeTarget = {
    classList: {
      add: (token) => classes.add(token),
      remove: (token) => classes.delete(token),
    },
    style: {
      opacity: "",
      filter: "",
      transition: "",
    },
    setAttribute: (name, value) => attrs.set(name, value),
    removeAttribute: (name) => attrs.delete(name),
  };
  return { target, classes, attrs };
}

describe("@onech/aiapps-chat-widget (onech Assist)", () => {
  it("applies and restores Focus Fade state on host canvas per AGENTS.md §4.6", () => {
    const { target, classes, attrs } = createMockCanvasTarget();

    const openState = applyFocusFade(target, true);
    expect(openState.active).toBe(true);
    expect(openState.opacity).toBe(FOCUS_FADE_OPACITY_VAR);
    expect(openState.filter).toBe(FOCUS_FADE_FILTER);
    expect(openState.transition).toBe(FOCUS_FADE_TRANSITION);
    expect(classes.has(FOCUS_FADE_CLASS)).toBe(true);
    expect(target.style.opacity).toBe("var(--ds-focus-fade-opacity, 0.48)");
    expect(target.style.filter).toBe("saturate(0.82)");
    expect(attrs.get("data-onech-focus-fade")).toBe("true");

    const closedState = applyFocusFade(target, false);
    expect(closedState.active).toBe(false);
    expect(classes.has(FOCUS_FADE_CLASS)).toBe(false);
    expect(target.style.opacity).toBe("");
    expect(target.style.filter).toBe("");
    expect(attrs.has("data-onech-focus-fade")).toBe(false);
    expect(computeFocusFadeState(false).active).toBe(false);
  });

  it("streams AG-UI text deltas, attaches deduplicated source citations, and triggers human handoff banner", () => {
    let state = createInitialChatState();
    state = appendUserMessage(state, "u-1", "Check wire fee waiver policy");

    state = applyAguiEvent(state, {
      type: "TEXT_MESSAGE_START",
      messageId: "a-1",
      role: "assistant",
    });
    expect(state.isStreaming).toBe(true);

    state = applyAguiEvent(state, {
      type: "TEXT_MESSAGE_CONTENT",
      messageId: "a-1",
      delta: "Waivers above SGD 150 ",
    });
    state = applyAguiEvent(state, {
      type: "TEXT_MESSAGE_CONTENT",
      messageId: "a-1",
      delta: "require specialist approval.",
    });

    const citation = {
      id: "cit-1",
      title: "AP Vendor Payment Policy (SG)",
      section: "Section 4.2",
      excerpt: "Requests above SGD 150 require finance specialist approval.",
      confidence: 0.94,
      documentId: "DOC-AP-2026-042",
    };

    state = applyAguiEvent(state, {
      type: "CITATION",
      messageId: "a-1",
      citation,
    });
    // Duplicate citation ID is ignored
    state = applyAguiEvent(state, {
      type: "CITATION",
      messageId: "a-1",
      citation,
    });

    state = applyAguiEvent(state, {
      type: "HANDOFF_REQUIRED",
      reason: "Fee waiver exceeds autonomous limit.",
      correlationId: "req_8f2a",
      queueName: "Finance Operations Desk",
    });

    state = applyAguiEvent(state, {
      type: "TEXT_MESSAGE_END",
      messageId: "a-1",
    });

    expect(state.isStreaming).toBe(false);
    const assistantMsg = state.messages.find((m) => m.id === "a-1");
    expect(assistantMsg?.content).toBe(
      "Waivers above SGD 150 require specialist approval.",
    );
    expect(assistantMsg?.citations).toHaveLength(1);
    expect(assistantMsg?.citations[0]?.documentId).toBe("DOC-AP-2026-042");
    expect(state.handoff).toEqual({
      required: true,
      reason: "Fee waiver exceeds autonomous limit.",
      correlationId: "req_8f2a",
      queueName: "Finance Operations Desk",
      confirmed: false,
    });

    const parsed = parseAguiSseLine(
      'data: {"type":"TEXT_MESSAGE_CONTENT","messageId":"a-1","delta":"ok"}',
    );
    expect(parsed?.type).toBe("TEXT_MESSAGE_CONTENT");
    expect(parseAguiSseLine("data: [DONE]")).toBeNull();
  });

  it("closes handoff modal before drawer on Escape key", () => {
    expect(
      resolveEscapeAction({ handoffModalOpen: true, drawerOpen: true }),
    ).toBe("close_modal");
    expect(
      resolveEscapeAction({ handoffModalOpen: false, drawerOpen: true }),
    ).toBe("close_drawer");
    expect(
      resolveEscapeAction({ handoffModalOpen: false, drawerOpen: false }),
    ).toBe("noop");
  });

  it("attaches open Shadow DOM with :host CSS isolation and design/tokens.css", () => {
    const appended: Array<{ tag: string; textContent: string | null; className: string; attrs: Record<string, string> }> = [];
    const shadowRoot = {
      appendChild: vi.fn((node: unknown) => {
        appended.push(node as (typeof appended)[number]);
        return node;
      }),
    };
    const attachShadow = vi.fn(() => shadowRoot);
    const host: ShadowHostLike = {
      shadowRoot: null,
      attachShadow,
      ownerDocument: {
        createElement: (tag: string) => {
          const el = {
            tag,
            textContent: null as string | null,
            className: "",
            attrs: {} as Record<string, string>,
            setAttribute(name: string, value: string) {
              this.attrs[name] = value;
            },
          };
          return el;
        },
      },
    };

    const result = createShadowHost(host, buildShadowStylesheet());
    expect(attachShadow).toHaveBeenCalledWith({ mode: "open" });
    expect(result.styleText).toContain(":host, :root");
    expect(result.styleText).toContain("--ds-focus-fade-opacity");
    expect(result.styleText).toContain("--ds-scrim");
    expect(scopeTokensForShadowHost(":root { --a: 1; }")).toBe(
      ":host, :root { --a: 1; }",
    );
    expect(appended).toHaveLength(2);
    expect(appended[0]?.tag).toBe("style");
    expect(appended[0]?.attrs["data-onech-tokens"]).toBe("hexel");
    expect(appended[1]?.className).toBe("onech-assist-mount");
  });
});
