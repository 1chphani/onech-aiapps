import type { BlueprintBundle } from "./contracts";

function needsQuotes(value: string): boolean {
  if (value === "") {
    return true;
  }
  if (/^(true|false|null|~|-?\d+(\.\d+)?)$/i.test(value)) {
    return true;
  }
  return /[:#[\]{},&*!|>'"%@`\n\r]/.test(value) || value.trim() !== value;
}

function formatScalar(value: string | number | boolean | null): string {
  if (value === null) {
    return "null";
  }
  if (typeof value === "boolean" || typeof value === "number") {
    return String(value);
  }
  return needsQuotes(value) ? JSON.stringify(value) : value;
}

function serializeYamlValue(value: unknown, indent: number): string {
  const pad = " ".repeat(indent);

  if (
    value === null ||
    typeof value === "string" ||
    typeof value === "number" ||
    typeof value === "boolean"
  ) {
    return formatScalar(value);
  }

  if (Array.isArray(value)) {
    if (value.length === 0) {
      return "[]";
    }
    return value
      .map((item) => {
        if (
          item === null ||
          typeof item === "string" ||
          typeof item === "number" ||
          typeof item === "boolean"
        ) {
          return `${pad}- ${formatScalar(item)}`;
        }
        const nested = serializeYamlValue(item, indent + 2);
        const lines = nested.split("\n");
        const firstLine = lines[0].slice(indent + 2);
        const rest = lines.slice(1).join("\n");
        return rest ? `${pad}- ${firstLine}\n${rest}` : `${pad}- ${firstLine}`;
      })
      .join("\n");
  }

  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).filter(
      ([, v]) => v !== undefined,
    );
    if (entries.length === 0) {
      return "{}";
    }
    return entries
      .map(([key, val]) => {
        if (
          val === null ||
          typeof val === "string" ||
          typeof val === "number" ||
          typeof val === "boolean"
        ) {
          return `${pad}${key}: ${formatScalar(val)}`;
        }
        if (Array.isArray(val) && val.length === 0) {
          return `${pad}${key}: []`;
        }
        if (!Array.isArray(val) && typeof val === "object" && Object.keys(val as object).length === 0) {
          return `${pad}${key}: {}`;
        }
        return `${pad}${key}:\n${serializeYamlValue(val, indent + 2)}`;
      })
      .join("\n");
  }

  return "";
}

export function toCanonicalYaml(data: unknown): string {
  return `${serializeYamlValue(data, 0)}\n`;
}

export interface ExportBundleFiles {
  requirementsYaml: string;
  policyYaml: string;
  customerJson: string;
  combinedJson: string;
}

export function buildExportBundle(bundle: BlueprintBundle): ExportBundleFiles {
  const requirementsYaml = toCanonicalYaml(bundle.requirements);
  const policyYaml = toCanonicalYaml(bundle.policy);
  const customerJson = `${JSON.stringify(bundle.customer, null, 2)}\n`;
  const combinedJson = `${JSON.stringify(bundle, null, 2)}\n`;

  return {
    requirementsYaml,
    policyYaml,
    customerJson,
    combinedJson,
  };
}

export function downloadTextFile(
  filename: string,
  content: string,
  mimeType = "text/plain;charset=utf-8",
): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
