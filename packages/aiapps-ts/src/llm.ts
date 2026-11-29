import { assertBedrockResidency, type DataResidencyMode } from "./config.js";
import { QuotaExceededError } from "./errors.js";

export interface BedrockInvokeRequest {
  modelId: string;
  prompt: string;
  maxTokens?: number;
  estimatedCostUsd?: number;
  role?: string;
}

export interface BedrockInvokeResponse {
  text: string;
  inputTokens: number;
  outputTokens: number;
  costUsd: number;
}

export interface BedrockTransport {
  invoke(request: BedrockInvokeRequest): Promise<BedrockInvokeResponse>;
}

export interface BedrockUsageRecord {
  modelId: string;
  inputTokens: number;
  outputTokens: number;
  costUsd: number;
  timestamp: string;
}

export interface BedrockUsageSnapshot {
  callCount: number;
  totalInputTokens: number;
  totalOutputTokens: number;
  totalCostUsd: number;
  history: readonly BedrockUsageRecord[];
}

export interface BedrockLlmClientOptions {
  transport: BedrockTransport;
  dataResidency?: DataResidencyMode;
  geoAllowed?: readonly string[];
  maxUsdPerCall?: number;
  maxUsdPerSession?: number;
}

/**
 * AWS Bedrock-only runtime LLM client wrapper enforcing residency rules,
 * per-call/per-session USD budgets, and guaranteed usage accounting via try/finally.
 */
export class BedrockLlmClient {
  private readonly transport: BedrockTransport;
  private readonly dataResidency: DataResidencyMode;
  private readonly geoAllowed: readonly string[];
  private readonly maxUsdPerCall?: number;
  private readonly maxUsdPerSession?: number;

  private callCount = 0;
  private totalInputTokens = 0;
  private totalOutputTokens = 0;
  private totalCostUsd = 0;
  private readonly history: BedrockUsageRecord[] = [];

  constructor(options: BedrockLlmClientOptions) {
    this.transport = options.transport;
    this.dataResidency = options.dataResidency ?? "region_only";
    this.geoAllowed = options.geoAllowed ?? [];
    this.maxUsdPerCall = options.maxUsdPerCall;
    this.maxUsdPerSession = options.maxUsdPerSession;
  }

  getUsage(): BedrockUsageSnapshot {
    return {
      callCount: this.callCount,
      totalInputTokens: this.totalInputTokens,
      totalOutputTokens: this.totalOutputTokens,
      totalCostUsd: this.totalCostUsd,
      history: [...this.history],
    };
  }

  async invoke(request: BedrockInvokeRequest): Promise<BedrockInvokeResponse> {
    // 1. Enforce Bedrock-only & data residency before any transport call
    assertBedrockResidency(request.modelId, {
      dataResidency: this.dataResidency,
      geoAllowed: this.geoAllowed,
      role: request.role,
    });

    // 2. Pre-flight budget checks on estimated cost / already-exhausted session budget
    if (
      this.maxUsdPerSession !== undefined &&
      this.totalCostUsd >= this.maxUsdPerSession
    ) {
      throw new QuotaExceededError(
        `Session LLM budget exhausted (${this.totalCostUsd.toFixed(4)} >= ${this.maxUsdPerSession.toFixed(4)} USD).`,
        { code: "ONECH_SESSION_BUDGET_EXCEEDED" },
      );
    }

    if (
      request.estimatedCostUsd !== undefined &&
      this.maxUsdPerCall !== undefined &&
      request.estimatedCostUsd > this.maxUsdPerCall
    ) {
      throw new QuotaExceededError(
        `Estimated call cost ${request.estimatedCostUsd.toFixed(4)} USD exceeds maxUsdPerCall ${this.maxUsdPerCall.toFixed(4)} USD.`,
        { code: "ONECH_CALL_BUDGET_EXCEEDED" },
      );
    }

    let response: BedrockInvokeResponse | undefined;
    try {
      response = await this.transport.invoke(request);

      if (this.maxUsdPerCall !== undefined && response.costUsd > this.maxUsdPerCall) {
        throw new QuotaExceededError(
          `Actual call cost ${response.costUsd.toFixed(4)} USD exceeded maxUsdPerCall ${this.maxUsdPerCall.toFixed(4)} USD.`,
          { code: "ONECH_CALL_BUDGET_EXCEEDED" },
        );
      }

      const projectedSessionCost = this.totalCostUsd + response.costUsd;
      if (
        this.maxUsdPerSession !== undefined &&
        projectedSessionCost > this.maxUsdPerSession
      ) {
        throw new QuotaExceededError(
          `Session LLM cost ${projectedSessionCost.toFixed(4)} USD exceeded maxUsdPerSession ${this.maxUsdPerSession.toFixed(4)} USD.`,
          { code: "ONECH_SESSION_BUDGET_EXCEEDED" },
        );
      }

      return response;
    } finally {
      // Account for usage even if post-call budget enforcement throws QuotaExceededError
      if (response !== undefined) {
        this.callCount += 1;
        this.totalInputTokens += response.inputTokens;
        this.totalOutputTokens += response.outputTokens;
        this.totalCostUsd += response.costUsd;
        this.history.push({
          modelId: request.modelId,
          inputTokens: response.inputTokens,
          outputTokens: response.outputTokens,
          costUsd: response.costUsd,
          timestamp: new Date().toISOString(),
        });
      }
    }
  }
}
