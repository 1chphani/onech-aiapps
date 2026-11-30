// The Content-Security-Policy CloudFront sends for Blueprint (infra/stacks/app_stack.py).
// `vite preview` serves the same header so the Playwright suite runs the real bundle under
// the production CSP (#35). src/__tests__/csp.test.ts fails if the two drift apart.
export const PRODUCTION_CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self' https://*.amazonaws.com",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "object-src 'none'",
].join("; ");
