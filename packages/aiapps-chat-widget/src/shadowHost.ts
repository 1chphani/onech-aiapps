import { StrictMode, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import tokensCss from "../../../design/tokens.css?raw";
import widgetCss from "./styles/widget.css?raw";
import { AssistWidget } from "./AssistWidget";
import type { OnechAssistConfig } from "./types";

export const ONECH_ASSIST_TAG = "onech-assist-widget";

export interface ShadowRootLike {
  appendChild: (node: unknown) => unknown;
}

export interface ShadowHostLike {
  shadowRoot: ShadowRootLike | null;
  attachShadow: (init: { mode: "open" }) => ShadowRootLike;
  ownerDocument?: {
    createElement: (tag: string) => {
      textContent: string | null;
      className: string;
      setAttribute: (name: string, value: string) => void;
    };
  };
}

export interface CreatedShadowHost {
  shadowRoot: ShadowRootLike;
  styleText: string;
  mountNode: unknown;
}

export function scopeTokensForShadowHost(rawCss: string): string {
  return rawCss.replace(/:root\b/g, ":host, :root");
}

export function buildShadowStylesheet(
  tokens: string = tokensCss,
  styles: string = widgetCss,
): string {
  const inlineStyles = styles.replace(/@import\s+["'][^"']*tokens\.css["'];?\s*/g, "");
  return `${scopeTokensForShadowHost(tokens)}\n${inlineStyles}`;
}

export function createShadowHost(
  hostElement: ShadowHostLike,
  stylesheetText: string = buildShadowStylesheet(),
): CreatedShadowHost {
  const shadowRoot =
    hostElement.shadowRoot ?? hostElement.attachShadow({ mode: "open" });

  const doc = hostElement.ownerDocument ?? globalThis.document;
  const styleEl = doc.createElement("style");
  styleEl.setAttribute("data-onech-tokens", "hexel");
  styleEl.textContent = stylesheetText;
  shadowRoot.appendChild(styleEl);

  const mountNode = doc.createElement("div");
  mountNode.className = "onech-assist-mount";
  shadowRoot.appendChild(mountNode);

  return {
    shadowRoot,
    styleText: stylesheetText,
    mountNode,
  };
}

export interface MountedOnechAssist {
  shadowRoot: ShadowRoot;
  unmount: () => void;
}

export function mountOnechAssist(
  hostElement: HTMLElement,
  config: OnechAssistConfig = {},
): MountedOnechAssist {
  const { shadowRoot, mountNode } = createShadowHost(
    hostElement as unknown as ShadowHostLike,
  );
  const reactRoot: Root = createRoot(mountNode as HTMLElement);
  reactRoot.render(
    createElement(StrictMode, null, createElement(AssistWidget, config)),
  );

  return {
    shadowRoot: shadowRoot as unknown as ShadowRoot,
    unmount: () => {
      reactRoot.unmount();
    },
  };
}

export function registerOnechAssistElement(
  tagName: string = ONECH_ASSIST_TAG,
): void {
  if (typeof customElements === "undefined" || customElements.get(tagName)) {
    return;
  }

  class OnechAssistElement extends HTMLElement {
    private mounted: MountedOnechAssist | null = null;

    connectedCallback(): void {
      if (this.mounted) return;
      const themeAttr = this.getAttribute("theme");
      const config: OnechAssistConfig = {
        brandName: this.getAttribute("brand-name") ?? undefined,
        region: this.getAttribute("region") ?? undefined,
        theme: themeAttr === "dark" ? "dark" : "light",
        initialOpen: this.hasAttribute("open"),
        hostCanvasSelector: this.getAttribute("host-canvas") ?? undefined,
      };
      this.mounted = mountOnechAssist(this, config);
    }

    disconnectedCallback(): void {
      this.mounted?.unmount();
      this.mounted = null;
    }
  }

  customElements.define(tagName, OnechAssistElement);
}
