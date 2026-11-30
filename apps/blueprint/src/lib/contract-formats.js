// Custom ajv formats for onech contracts. Plain JS so the build-time generator
// (scripts/build-validators.mjs, run by Node) and the browser bundle share one copy.

const ISO_DATE_TIME_RE =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;

export function isValidUri(value) {
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" || parsed.protocol === "http:" || parsed.protocol === "ssh:";
  } catch {
    return false;
  }
}

export function isValidDateTime(value) {
  return ISO_DATE_TIME_RE.test(value) && !Number.isNaN(Date.parse(value));
}

export const formats = {
  uri: { type: "string", validate: isValidUri },
  "date-time": { type: "string", validate: isValidDateTime },
};
