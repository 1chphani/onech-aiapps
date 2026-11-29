export interface FocusFadeStyle {
  active: boolean;
  className: string;
  opacity: string;
  filter: string;
  transition: string;
}

export interface FocusFadeTarget {
  classList: {
    add: (token: string) => void;
    remove: (token: string) => void;
  };
  style: {
    opacity: string;
    filter: string;
    transition: string;
  };
  setAttribute: (name: string, value: string) => void;
  removeAttribute: (name: string) => void;
}

export const FOCUS_FADE_CLASS = "host-faded";
export const FOCUS_FADE_OPACITY_VAR = "var(--ds-focus-fade-opacity, 0.48)";
export const FOCUS_FADE_FILTER = "saturate(0.82)";
export const FOCUS_FADE_TRANSITION = "opacity 180ms ease, filter 180ms ease";

export function computeFocusFadeState(isOpen: boolean): FocusFadeStyle {
  if (!isOpen) {
    return {
      active: false,
      className: "",
      opacity: "",
      filter: "",
      transition: FOCUS_FADE_TRANSITION,
    };
  }
  return {
    active: true,
    className: FOCUS_FADE_CLASS,
    opacity: FOCUS_FADE_OPACITY_VAR,
    filter: FOCUS_FADE_FILTER,
    transition: FOCUS_FADE_TRANSITION,
  };
}

export function applyFocusFade(
  target: FocusFadeTarget | null | undefined,
  isOpen: boolean,
): FocusFadeStyle {
  const next = computeFocusFadeState(isOpen);
  if (!target) {
    return next;
  }
  if (next.active) {
    target.classList.add(FOCUS_FADE_CLASS);
    target.style.opacity = next.opacity;
    target.style.filter = next.filter;
    target.style.transition = next.transition;
    target.setAttribute("data-onech-focus-fade", "true");
  } else {
    target.classList.remove(FOCUS_FADE_CLASS);
    target.style.opacity = "";
    target.style.filter = "";
    target.style.transition = next.transition;
    target.removeAttribute("data-onech-focus-fade");
  }
  return next;
}

export function resolveEscapeAction(params: {
  handoffModalOpen: boolean;
  drawerOpen: boolean;
}): "close_modal" | "close_drawer" | "noop" {
  if (params.handoffModalOpen) {
    return "close_modal";
  }
  if (params.drawerOpen) {
    return "close_drawer";
  }
  return "noop";
}
