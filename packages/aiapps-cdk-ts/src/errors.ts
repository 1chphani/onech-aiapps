/**
 * Synth-time structured errors for `@onech/aiapps-cdk` matching the 15-code exit matrix.
 */

export class OnechCdkError extends Error {
  readonly code: string;
  readonly exitCode: number;

  constructor(cause: string, code = "ONECH_CDK_ERROR", exitCode = 1) {
    super(`[${code}] ${cause}`);
    this.name = new.target.name;
    this.code = code;
    this.exitCode = exitCode;
    Object.setPrototypeOf(this, new.target.prototype);
  }
}

export class ConfigError extends OnechCdkError {
  constructor(cause: string, code = "ONECH_CONFIG_INVALID") {
    super(cause, code, 64);
  }
}

export class PolicyViolationError extends OnechCdkError {
  constructor(cause: string, code = "ONECH_POLICY_CONFLICT") {
    super(cause, code, 10);
  }
}

export class ResidencyError extends PolicyViolationError {
  constructor(cause: string, code = "ONECH_RESIDENCY_VIOLATION") {
    super(cause, code);
  }
}
