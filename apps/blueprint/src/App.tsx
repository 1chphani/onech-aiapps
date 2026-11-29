import { useEffect, useState } from "react";
import { Activity, FileSliders, Moon, Sun } from "lucide-react";
import { ReadinessViewer } from "./components/ReadinessViewer";
import { RequirementsForm } from "./components/RequirementsForm";

type ActiveTab = "authoring" | "readiness";
type ThemeMode = "light" | "dark";

export function App() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("authoring");
  const [theme, setTheme] = useState<ThemeMode>("light");
  const [statusMessage, setStatusMessage] = useState<string>("");

  useEffect(() => {
    if (theme === "dark") {
      document.documentElement.setAttribute("data-theme", "dark");
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
  }, [theme]);

  return (
    <div className="min-h-screen flex flex-col">
      {/* Top Chrome Bar */}
      <header
        className="bp-surface border-b"
        style={{ borderColor: "var(--ds-hairline)" }}
      >
        <div className="max-w-7xl mx-auto px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            {/* Hexel Geometric Mark using var(--ds-*) */}
            <svg
              width="28"
              height="28"
              viewBox="0 0 28 28"
              fill="none"
              aria-hidden="true"
            >
              <polygon
                points="14,2 25,8 25,20 14,26 3,20 3,8"
                stroke="var(--ds-primary)"
                strokeWidth="1.75"
                fill="var(--ds-subtle)"
              />
              <polygon
                points="14,9 19,12 19,16 14,19 9,16 9,12"
                fill="var(--ds-primary)"
              />
              <circle cx="25" cy="8" r="2.2" fill="var(--ds-accent)" />
            </svg>
            <div>
              <h1 className="text-base font-semibold leading-tight">
                onech Blueprint
              </h1>
              <p className="text-xs bp-muted">
                1CloudHub static authoring and deal-readiness workbench
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <span className="sh-badge sh-badge-mint px-2.5 py-1 text-xs bp-mono">
              Offline browser mode · ap-southeast-1
            </span>
            <button
              type="button"
              onClick={() => setTheme((prev) => (prev === "light" ? "dark" : "light"))}
              aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}
              className="sh-btn-outline px-3 py-1.5 text-xs inline-flex items-center gap-1.5"
            >
              {theme === "light" ? (
                <>
                  <Moon size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>Dark mode</span>
                </>
              ) : (
                <>
                  <Sun size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>Light mode</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* Primary workspace navigation */}
        <nav
          aria-label="Primary workspace navigation"
          className="max-w-7xl mx-auto px-5 pb-3 flex flex-wrap gap-2"
        >
          <button
            type="button"
            aria-current={activeTab === "authoring" ? "page" : undefined}
            onClick={() => setActiveTab("authoring")}
            className={`${
              activeTab === "authoring" ? "sh-btn-primary" : "sh-btn-outline"
            } px-4 py-2 text-xs inline-flex items-center gap-1.5`}
          >
            <FileSliders size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>Requirements and policy intake</span>
          </button>

          <button
            type="button"
            aria-current={activeTab === "readiness" ? "page" : undefined}
            onClick={() => setActiveTab("readiness")}
            className={`${
              activeTab === "readiness" ? "sh-btn-primary" : "sh-btn-outline"
            } px-4 py-2 text-xs inline-flex items-center gap-1.5`}
          >
            <Activity size={14} strokeWidth={1.5} aria-hidden="true" />
            <span>Readiness and drift viewer</span>
          </button>
        </nav>
      </header>

      {/* Main content */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-5 py-6 space-y-4">
        <div
          aria-live="polite"
          className={statusMessage ? "sh-notice sh-notice-sky px-4 py-2.5 text-xs" : "sr-only"}
        >
          {statusMessage}
        </div>

        {activeTab === "authoring" ? (
          <RequirementsForm onNotify={setStatusMessage} />
        ) : (
          <ReadinessViewer onNotify={setStatusMessage} />
        )}
      </main>
    </div>
  );
}
