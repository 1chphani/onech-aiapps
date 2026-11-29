import { registerOnechAssistElement } from "./shadowHost";

export * from "./index";

if (typeof window !== "undefined") {
  registerOnechAssistElement();
}
