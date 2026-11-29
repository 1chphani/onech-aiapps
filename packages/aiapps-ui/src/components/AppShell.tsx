import type { ReactNode } from "react";
import { Moon, Sun } from "lucide-react";

export interface NavTabItem {
  id: string;
  label: string;
  badgeCount?: number;
}

export interface AppShellProps {
  appName: string;
  subtitle?: string;
  regionLabel?: string;
  tabs: readonly NavTabItem[];
  activeTab: string;
  onSelectTab: (tabId: string) => void;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  headerActions?: ReactNode;
  children: ReactNode;
}

export function AppShell({
  appName,
  subtitle,
  regionLabel = "ap-southeast-1",
  tabs,
  activeTab,
  onSelectTab,
  theme,
  onToggleTheme,
  headerActions,
  children,
}: AppShellProps) {
  return (
    <div className="ui-shell flex flex-col" data-theme={theme}>
      <header className="ui-header sticky top-0 z-30">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-3.5">
          <div className="flex items-center gap-3.5">
            <div
              className="sh-badge sh-badge-sky px-2.5 py-1 text-xs font-semibold tracking-wider uppercase"
              aria-hidden="true"
            >
              1CH
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h1 className="text-base font-semibold tracking-tight">{appName}</h1>
                <span className="sh-badge px-2 py-0.5 text-[11px] ui-mono">{regionLabel}</span>
              </div>
              {subtitle ? <p className="text-xs ui-muted">{subtitle}</p> : null}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {headerActions}
            <button
              type="button"
              onClick={onToggleTheme}
              className="sh-btn-outline inline-flex items-center gap-2 px-3 py-1.5 text-xs"
              aria-label={`Switch to ${theme === "light" ? "dark" : "light"} mode`}
            >
              {theme === "light" ? <Moon className="h-3.5 w-3.5" aria-hidden="true" /> : <Sun className="h-3.5 w-3.5" aria-hidden="true" />}
              <span>{theme === "light" ? "Dark mode" : "Light mode"}</span>
            </button>
          </div>
        </div>

        <nav
          className="mx-auto flex max-w-7xl flex-wrap items-center gap-2 border-t border-[var(--ds-hairline)] px-6 py-2.5"
          role="tablist"
          aria-label={`${appName} sections`}
        >
          {tabs.map((tab) => {
            const selected = tab.id === activeTab;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => onSelectTab(tab.id)}
                className="sh-chip inline-flex items-center gap-2 px-3.5 py-1.5 text-xs"
              >
                <span>{tab.label}</span>
                {typeof tab.badgeCount === "number" ? (
                  <span className="ui-mono text-[11px] ui-faint">({tab.badgeCount})</span>
                ) : null}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-6">{children}</main>
    </div>
  );
}
