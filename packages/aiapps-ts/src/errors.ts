/**
 * Structured errors and canonical 15-code CLI exit matrix for `@onech/aiapps`.
 * Mirrors `packages/aiapps/src/onech/aiapps/errors.py` 1:1.
 */

export enum ExitCode {
  OK = 0,
  INTERNAL_ERROR = 1,
  NOT_FOUND = 3,
  AUTH = 4,
  RETRYABLE = 5,
  UNHEALTHY = 6,
  GATE_FAILED = 7,
  POLICY_CONFLICT = 10,
  GAPS_FOUND = 11,
  REFUSED_CONTEXT = 12,
  APPROVAL_MISSING = 13,
  VERSION_SKEW = 14,
  DESTRUCTIVE_BLOCKED = 15,
  USAGE = 64,
  INTERRUPTED = 130,
}

export const EXIT_CODE_HTTP_STATUS: Readonly<Record<ExitCode, number | null>> = {
  [ExitCode.OK]: null,
  [ExitCode.INTERNAL_ERROR]: 500,
  [ExitCode.NOT_FOUND]: 404,
  [ExitCode.AUTH]: 401,
  [ExitCode.RETRYABLE]: 503,
  [ExitCode.UNHEALTHY]: 503,
  [ExitCode.GATE_FAILED]: 422,
  [ExitCode.POLICY_CONFLICT]: 409,
  [ExitCode.GAPS_FOUND]: 422,
  [ExitCode.REFUSED_CONTEXT]: 403,
  [ExitCode.APPROVAL_MISSING]: 403,
  [ExitCode.VERSION_SKEW]: 409,
  [ExitCode.DESTRUCTIVE_BLOCKED]: 409,
  [ExitCode.USAGE]: 400,
  [ExitCode.INTERRUPTED]: 499,
};

export interface OnechErrorOptions {
  code?: string;
  exitCode?: ExitCode;
  httpStatus?: number | null;
  validValues?: readonly string[];
  remediation?: string;
  docPath?: string;
  retryable?: boolean;
}

export interface SerializedOnechError {
  code: string;
  exit_code: number;
  http_status: number | null;
  cause: string;
  valid_values: string[];
  remediation: string;
  doc_path: string;
  retryable: boolean;
}

export class OnechError extends Error {
  static readonly defaultCode: string = "ONECH_INTERNAL_ERROR";
  static readonly defaultExitCode: ExitCode = ExitCode.INTERNAL_ERROR;
  static readonly defaultRetryable: boolean = false;

  readonly code: string;
  readonly exitCode: ExitCode;
  readonly httpStatus: number | null;
  readonly errorCause: string;
  readonly validValues: string[];
  readonly remediation: string;
  readonly docPath: string;
  readonly retryable: boolean;

  constructor(cause: string, options: OnechErrorOptions = {}) {
    const ctor = new.target as typeof OnechError;
    const code = options.code ?? ctor.defaultCode;
    const exitCode = options.exitCode ?? ctor.defaultExitCode;
    const httpStatus =
      options.httpStatus !== undefined ? options.httpStatus : EXIT_CODE_HTTP_STATUS[exitCode];

    super(`[${code}] ${cause}`);
    this.name = new.target.name;
    this.code = code;
    this.exitCode = exitCode;
    this.httpStatus = httpStatus;
    this.errorCause = cause;
    this.validValues = options.validValues ? [...options.validValues] : [];
    this.remediation =
      options.remediation ?? "Inspect the cause and consult the referenced documentation.";
    this.docPath = options.docPath ?? "docs/spec.md";
    this.retryable = options.retryable ?? ctor.defaultRetryable;
    Object.setPrototypeOf(this, new.target.prototype);
  }

  toDict(): SerializedOnechError {
    return {
      code: this.code,
      exit_code: Number(this.exitCode),
      http_status: this.httpStatus,
      cause: this.errorCause,
      valid_values: [...this.validValues],
      remediation: this.remediation,
      doc_path: this.docPath,
      retryable: this.retryable,
    };
  }

  toJSON(): SerializedOnechError {
    return this.toDict();
  }
}

export class ConfigError extends OnechError {
  static override readonly defaultCode: string = "ONECH_CONFIG_INVALID";
  static override readonly defaultExitCode: ExitCode = ExitCode.USAGE;
}

export class PolicyViolationError extends OnechError {
  static override readonly defaultCode: string = "ONECH_POLICY_CONFLICT";
  static override readonly defaultExitCode: ExitCode = ExitCode.POLICY_CONFLICT;
}

export class ResidencyError extends PolicyViolationError {
  static override readonly defaultCode: string = "ONECH_RESIDENCY_VIOLATION";
  static override readonly defaultExitCode: ExitCode = ExitCode.POLICY_CONFLICT;
}

export class QuotaExceededError extends OnechError {
  static override readonly defaultCode: string = "ONECH_QUOTA_EXCEEDED";
  static override readonly defaultExitCode: ExitCode = ExitCode.POLICY_CONFLICT;

  constructor(cause: string, options: OnechErrorOptions = {}) {
    super(cause, { httpStatus: 429, ...options });
  }
}

export class AuthError extends OnechError {
  static override readonly defaultCode: string = "ONECH_AUTH_FAILED";
  static override readonly defaultExitCode: ExitCode = ExitCode.AUTH;
}

export class ExternalServiceError extends OnechError {
  static override readonly defaultCode: string = "ONECH_EXTERNAL_SERVICE_ERROR";
  static override readonly defaultExitCode: ExitCode = ExitCode.RETRYABLE;
  static override readonly defaultRetryable: boolean = true;
}

export class LoopDetectedError extends PolicyViolationError {
  static override readonly defaultCode: string = "ONECH_LOOP_DETECTED";
  static override readonly defaultExitCode: ExitCode = ExitCode.POLICY_CONFLICT;
}

export class MaxHopsExceededError extends PolicyViolationError {
  static override readonly defaultCode: string = "ONECH_MAX_HOPS_EXCEEDED";
  static override readonly defaultExitCode: ExitCode = ExitCode.POLICY_CONFLICT;
}

export class DeadlineExceededError extends OnechError {
  static override readonly defaultCode: string = "ONECH_DEADLINE_EXCEEDED";
  static override readonly defaultExitCode: ExitCode = ExitCode.RETRYABLE;

  constructor(cause: string, options: OnechErrorOptions = {}) {
    super(cause, { httpStatus: 504, ...options });
  }
}
