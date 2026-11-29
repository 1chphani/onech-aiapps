import type { KpiTileData, SemanticTone } from "../types";

export interface KpiTilesProps {
  tiles: readonly KpiTileData[];
}

function toneBadgeClass(tone: SemanticTone = "sky"): string {
  switch (tone) {
    case "mint":
      return "sh-badge sh-badge-mint";
    case "orange":
      return "sh-badge sh-badge-warning";
    case "rose":
      return "sh-badge sh-badge-rose";
    default:
      return "sh-badge sh-badge-sky";
  }
}

export function KpiTiles({ tiles }: KpiTilesProps) {
  return (
    <section
      className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
      aria-label="Key operational indicators"
    >
      {tiles.map((tile) => (
        <article key={tile.id} className="sh-card flex flex-col justify-between p-4">
          <div className="flex items-start justify-between gap-2">
            <p className="ui-kicker">{tile.label}</p>
            {tile.delta ? (
              <span className={`${toneBadgeClass(tile.tone)} px-2 py-0.5 text-[11px] ui-mono`}>
                {tile.delta}
              </span>
            ) : null}
          </div>

          <p className="mt-2.5 text-2xl font-semibold tracking-tight ui-mono">{tile.value}</p>

          {tile.helperText ? (
            <p className="mt-1.5 text-xs ui-muted">{tile.helperText}</p>
          ) : null}
        </article>
      ))}
    </section>
  );
}
