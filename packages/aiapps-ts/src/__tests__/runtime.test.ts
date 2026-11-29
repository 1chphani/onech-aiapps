import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  BedrockLlmClient,
  ConfigError,
  DeadlineExceededError,
  EXIT_CODE_HTTP_STATUS,
  ExitCode,
  ExternalServiceError,
  FeedbackStore,
  HitlQueue,
  InMemoryS3Transport,
  LoopDetectedError,
  MaxHopsExceededError,
  OnechError,
  PolicyViolationError,
  QuotaExceededError,
  ResidencyError,
  TenantStorage,
  Workflow,
  kmsEncryptionContext,
  parseConfig,
  tenantObjectKey,
  tenantScope,
  validateConfig,
  type BedrockTransport,
  type SqlExecutor,
} from "../index.js";

const SCHEMA_PATH = resolve(
  fileURLToPath(new URL("../../../../contracts/v1/onech.schema.json", import.meta.url)),
);

const VALID_ONECH_YAML = `
version: 1
customer: acme-sg
aiapps:
  profile: strict
  region: ap-southeast-1
  tenancy:
    mode: pooled
  llm:
    inference: in_region
    models:
      primary:
        id: anthropic.claude-sonnet-5
  auth:
    mode: cognito_native
  db:
    engine: rds_pg_18
  apps:
    - recipe: docai-invoice
`;

describe("errors & 15-code ExitCode matrix", () => {
  it("defines all 15 canonical exit codes with matching HTTP status codes", () => {
    const numericCodes = Object.values(ExitCode).filter((v) => typeof v === "number");
    expect(numericCodes).toHaveLength(15);
    expect(ExitCode.OK).toBe(0);
    expect(ExitCode.POLICY_CONFLICT).toBe(10);
    expect(ExitCode.USAGE).toBe(64);
    expect(ExitCode.INTERRUPTED).toBe(130);
    expect(EXIT_CODE_HTTP_STATUS[ExitCode.OK]).toBeNull();
    expect(EXIT_CODE_HTTP_STATUS[ExitCode.POLICY_CONFLICT]).toBe(409);
  });

  it("serializes OnechError subclasses cleanly to contract format", () => {
    const quotaErr = new QuotaExceededError("budget reached");
    expect(quotaErr.httpStatus).toBe(429);
    expect(quotaErr.exitCode).toBe(ExitCode.POLICY_CONFLICT);
    expect(quotaErr.toDict()).toMatchObject({
      code: "ONECH_QUOTA_EXCEEDED",
      exit_code: 10,
      http_status: 429,
      cause: "budget reached",
      retryable: false,
    });

    const extErr = new ExternalServiceError("transient");
    expect(extErr.retryable).toBe(true);
    expect(extErr.exitCode).toBe(ExitCode.RETRYABLE);

    const dlErr = new DeadlineExceededError("timeout");
    expect(dlErr.httpStatus).toBe(504);

    const baseErr = new OnechError("boom");
    expect(baseErr.exitCode).toBe(ExitCode.INTERNAL_ERROR);
  });
});

describe("config & contract schema validation", () => {
  it("validates a compliant onech.yaml against contracts/v1/onech.schema.json", () => {
    const cfg = parseConfig(VALID_ONECH_YAML, { schemaPath: SCHEMA_PATH });
    expect(cfg.customer).toBe("acme-sg");
    expect(cfg.aiapps.tenancy.mode).toBe("pooled");
    expect(cfg.aiapps.region).toBe("ap-southeast-1");
  });

  it("defaults tenancy.mode to 'pooled' when omitted", () => {
    const cfg = validateConfig(
      {
        version: 1,
        customer: "bank-sg",
        aiapps: {
          profile: "standard",
          llm: {
            inference: "in_region",
            models: { primary: { id: "anthropic.claude-sonnet-5" } },
          },
          auth: { mode: "cognito_native" },
          db: { engine: "rds_pg_18" },
          apps: [{ recipe: "rag-chat" }],
        },
      },
      { schemaPath: SCHEMA_PATH },
    );
    expect(cfg.aiapps.tenancy.mode).toBe("pooled");
    expect(cfg.aiapps.region).toBe("ap-southeast-1");
  });

  it("rejects unknown top-level or nested keys (additionalProperties: false)", () => {
    expect(() =>
      validateConfig(
        {
          version: 1,
          customer: "bank-sg",
          unexpected_key: true,
          aiapps: {
            profile: "standard",
            region: "ap-southeast-1",
            tenancy: { mode: "pooled" },
            llm: {
              inference: "in_region",
              models: { primary: { id: "anthropic.claude-sonnet-5" } },
            },
            auth: { mode: "cognito_native" },
            db: { engine: "rds_pg_18" },
            apps: [{ recipe: "rag-chat" }],
          },
        },
        { schemaPath: SCHEMA_PATH },
      ),
    ).toThrow(ConfigError);
  });

  it("rejects global.*, apac.*, us.*, eu.* under region_only and sg_only residency", () => {
    for (const badModel of [
      "global.anthropic.claude-haiku-5",
      "apac.amazon.nova-pro-v1:0",
      "us.anthropic.claude-sonnet-5",
      "eu.anthropic.claude-sonnet-5",
    ]) {
      expect(() =>
        validateConfig(
          {
            version: 1,
            customer: "bank-sg",
            aiapps: {
              profile: "strict",
              region: "ap-southeast-1",
              tenancy: { mode: "pooled" },
              llm: {
                inference: "in_region",
                models: { primary: { id: badModel } },
              },
              auth: { mode: "cognito_native" },
              db: { engine: "rds_pg_18" },
              apps: [{ recipe: "docai-invoice" }],
            },
          },
          { schemaPath: SCHEMA_PATH, dataResidency: "region_only" },
        ),
      ).toThrow(ResidencyError);
    }
  });

  it("rejects non-Bedrock providers with PolicyViolationError", () => {
    expect(() =>
      validateConfig(
        {
          version: 1,
          customer: "bank-sg",
          aiapps: {
            profile: "standard",
            region: "ap-southeast-1",
            tenancy: { mode: "pooled" },
            llm: {
              inference: "in_region",
              models: { primary: { id: "openai/gpt-5" } },
            },
            auth: { mode: "cognito_native" },
            db: { engine: "rds_pg_18" },
            apps: [{ recipe: "rag-chat" }],
          },
        },
        { schemaPath: SCHEMA_PATH },
      ),
    ).toThrow(PolicyViolationError);
  });
});

describe("db.tenantScope", () => {
  it("executes SET LOCAL app.tenant_id before running callback", async () => {
    const calls: Array<{ sql: string; params?: readonly unknown[] }> = [];
    const executor: SqlExecutor = {
      query(sql, params) {
        calls.push({ sql, params });
        return { rows: [] };
      },
    };

    const result = await tenantScope(executor, "tenant-sg-01", async (exec) => {
      await exec.query("SELECT * FROM documents");
      return "ok";
    });

    expect(result).toBe("ok");
    expect(calls[0]).toEqual({
      sql: "SELECT set_config('app.tenant_id', $1, true)",
      params: ["tenant-sg-01"],
    });
    expect(calls[1]?.sql).toBe("SELECT * FROM documents");
    expect(calls[2]).toEqual({
      sql: "SELECT set_config('app.tenant_id', '', true)",
      params: [],
    });
  });

  it("denies empty, null, or undefined tenantId with PolicyViolationError", async () => {
    const executor: SqlExecutor = { query: () => undefined };
    await expect(tenantScope(executor, "", () => "x")).rejects.toThrow(PolicyViolationError);
    await expect(tenantScope(executor, "   ", () => "x")).rejects.toThrow(PolicyViolationError);
    await expect(tenantScope(executor, null, () => "x")).rejects.toThrow(PolicyViolationError);
    await expect(tenantScope(executor, undefined, () => "x")).rejects.toThrow(
      PolicyViolationError,
    );
  });
});

describe("llm.BedrockLlmClient", () => {
  it("enforces residency, budgets, and accounts usage even on budget breach (try/finally)", async () => {
    const transport: BedrockTransport = {
      async invoke(req) {
        return {
          text: `echo:${req.prompt}`,
          inputTokens: 100,
          outputTokens: 50,
          costUsd: 0.75,
        };
      },
    };

    const client = new BedrockLlmClient({
      transport,
      dataResidency: "region_only",
      maxUsdPerCall: 1.0,
      maxUsdPerSession: 1.0,
    });

    // Rejects cross-region model before calling transport
    await expect(
      client.invoke({ modelId: "global.anthropic.claude-haiku-5", prompt: "hi" }),
    ).rejects.toThrow(ResidencyError);

    // Rejects non-Bedrock model
    await expect(client.invoke({ modelId: "gemini-2.5-pro", prompt: "hi" })).rejects.toThrow(
      PolicyViolationError,
    );

    // First call succeeds ($0.75 <= $1.00)
    const first = await client.invoke({
      modelId: "anthropic.claude-sonnet-5",
      prompt: "hello",
    });
    expect(first.text).toBe("echo:hello");
    expect(client.getUsage().totalCostUsd).toBeCloseTo(0.75);

    // Second call breaches session budget ($1.50 > $1.00), yet usage MUST still be accounted!
    await expect(
      client.invoke({ modelId: "anthropic.claude-sonnet-5", prompt: "again" }),
    ).rejects.toThrow(QuotaExceededError);

    const usage = client.getUsage();
    expect(usage.callCount).toBe(2);
    expect(usage.totalInputTokens).toBe(200);
    expect(usage.totalOutputTokens).toBe(100);
    expect(usage.totalCostUsd).toBeCloseTo(1.5);
  });
});

describe("storage.TenantStorage", () => {
  it("prefixes keys with tenants/<tenant_id>/ and attaches KMS EncryptionContext", async () => {
    const transport = new InMemoryS3Transport();
    const storage = new TenantStorage({
      bucket: "onech-acme-prod-ingest",
      kmsKeyId: "arn:aws:kms:ap-southeast-1:111122223333:key/demo",
      transport,
    });

    const fullKey = await storage.put("tenant-a", "invoices/2026/inv-01.pdf", "pdf-bytes");
    expect(fullKey).toBe("tenants/tenant-a/invoices/2026/inv-01.pdf");

    const stored = transport.objects.get(`onech-acme-prod-ingest/${fullKey}`);
    expect(stored?.ServerSideEncryption).toBe("aws:kms");
    expect(stored?.EncryptionContext).toEqual({ tenant_id: "tenant-a" });
    expect(await storage.get("tenant-a", "invoices/2026/inv-01.pdf")).toBe("pdf-bytes");
    expect(kmsEncryptionContext("tenant-a")).toEqual({ tenant_id: "tenant-a" });
  });

  it("rejects path traversal and empty tenantId", () => {
    expect(() => tenantObjectKey("", "file.txt")).toThrow(PolicyViolationError);
    expect(() => tenantObjectKey("tenant-a", "../tenant-b/secret.txt")).toThrow(
      PolicyViolationError,
    );
    expect(() => tenantObjectKey("tenant-a", "/etc/passwd")).toThrow(PolicyViolationError);
    expect(() => tenantObjectKey("tenant-a", "a/../../b")).toThrow(PolicyViolationError);
  });
});

describe("hitl.HitlQueue", () => {
  it("enforces proposerId !== approverId and records field diffs", () => {
    const queue = new HitlQueue();
    const task = queue.createReview({
      tenantId: "tenant-a",
      documentId: "doc-101",
      proposerId: "user-alice",
      fields: { amount: 100, currency: "SGD" },
    });

    // Self-approval MUST fail with PolicyViolationError (including mixed-case / whitespace)
    for (const selfApprover of ["user-alice", "USER-ALICE", " User-Alice "]) {
      expect(() =>
        queue.submitDecision({
          tenantId: "tenant-a",
          reviewId: task.reviewId,
          approverId: selfApprover,
          decision: "approve",
        }),
      ).toThrow(PolicyViolationError);
    }

    // Independent approver succeeds with diff audit
    const updated = queue.submitDecision({
      tenantId: "tenant-a",
      reviewId: task.reviewId,
      approverId: "user-bob",
      decision: "edit",
      editedFields: { amount: 125 },
      comment: "Corrected total from line items",
    });

    expect(updated.status).toBe("approved");
    expect(updated.fields["amount"]).toBe(125);
    expect(updated.decisions[0]?.diffs).toEqual([
      { field: "amount", before: 100, after: 125 },
    ]);
    expect(queue.listPending("tenant-a")).toHaveLength(0);

    // Quorum >= 2 blocks case-variant duplicate approver
    const qTask = queue.createReview({
      tenantId: "tenant-a",
      documentId: "doc-102",
      proposerId: "user-alice",
      fields: { amount: 500 },
      quorum: 2,
    });
    queue.submitDecision({
      tenantId: "tenant-a",
      reviewId: qTask.reviewId,
      approverId: "user-bob",
      decision: "approve",
    });
    expect(() =>
      queue.submitDecision({
        tenantId: "tenant-a",
        reviewId: qTask.reviewId,
        approverId: "USER-BOB",
        decision: "approve",
      }),
    ).toThrow(PolicyViolationError);
  });
});

describe("jobs.Workflow", () => {
  it("detects cycles with ExitCode.POLICY_CONFLICT (10)", () => {
    let caught: unknown;
    try {
      new Workflow<number>([
        { id: "a", dependsOn: ["b"], handler: (env) => ({ payload: env.payload + 1 }) },
        { id: "b", dependsOn: ["a"], handler: (env) => ({ payload: env.payload + 1 }) },
      ]);
    } catch (err) {
      caught = err;
    }
    expect(caught).toBeInstanceOf(LoopDetectedError);
    expect((caught as LoopDetectedError).exitCode).toBe(ExitCode.POLICY_CONFLICT);
  });

  it("enforces maxHops and maxCostUsd circuit breakers", async () => {
    const wfHops = new Workflow<number>(
      [
        { id: "s1", handler: (e) => ({ payload: e.payload + 1, costUsd: 0.1 }) },
        { id: "s2", dependsOn: ["s1"], handler: (e) => ({ payload: e.payload + 1, costUsd: 0.1 }) },
      ],
      { maxHops: 1 },
    );
    await expect(
      wfHops.run({ runId: "r1", tenantId: "tenant-a", payload: 0 }),
    ).rejects.toThrow(MaxHopsExceededError);

    const wfCost = new Workflow<number>(
      [
        { id: "s1", handler: (e) => ({ payload: e.payload + 1, costUsd: 0.6 }) },
        { id: "s2", dependsOn: ["s1"], handler: (e) => ({ payload: e.payload + 1, costUsd: 0.6 }) },
      ],
      { maxHops: 5, maxCostUsd: 1.0 },
    );
    await expect(
      wfCost.run({ runId: "r2", tenantId: "tenant-a", payload: 0 }),
    ).rejects.toThrow(QuotaExceededError);

    const okWf = new Workflow<number>(
      [
        { id: "extract", handler: (e) => ({ payload: e.payload + 10, costUsd: 0.2 }) },
        {
          id: "validate",
          dependsOn: ["extract"],
          handler: (e) => ({ payload: e.payload * 2, costUsd: 0.1 }),
        },
      ],
      { maxHops: 5, maxCostUsd: 1.0 },
    );
    const out = await okWf.run({ runId: "r3", tenantId: "tenant-a", payload: 5 });
    expect(out.payload).toBe(30);
    expect(out.trace).toEqual(["extract", "validate"]);
    expect(out.costUsd).toBeCloseTo(0.3);
  });
});

describe("feedback.FeedbackStore", () => {
  it("records KMS/TTL metadata, supports deleteSubject, and produces zero-payload cadenceReport", () => {
    const store = new FeedbackStore();
    const entry1 = store.record({
      tenantId: "tenant-a",
      traceId: "trace-001",
      subjectId: "subj-alice",
      signal: "field_correction",
      source: "hitl_reviewer",
      tier: 2,
      label: "fail",
      payloadText: "SENSITIVE_CUSTOMER_PAYLOAD_DO_NOT_LEAK",
    });
    expect(entry1.kmsKeyArn).toContain("arn:aws:kms:");
    expect(entry1.ttlEpochS).toBeGreaterThan(Math.floor(Date.now() / 1000));

    store.record({
      tenantId: "tenant-a",
      traceId: "trace-002",
      subjectId: "subj-bob",
      signal: "thumbs",
      source: "chat_user",
      tier: 1,
      label: "pass",
      payloadText: "ANOTHER_PRIVATE_PAYLOAD",
    });

    const reportBefore = store.cadenceReport("tenant-a");
    expect(reportBefore.totalEvents).toBe(2);
    expect(reportBefore.passCount).toBe(1);
    expect(reportBefore.failCount).toBe(1);
    expect(reportBefore.passRate).toBeCloseTo(0.5);
    expect(reportBefore.traceIds).toEqual(["trace-001", "trace-002"]);

    // Verify zero-payload invariant: serialized report never contains payloadText or subjectId
    const serialized = JSON.stringify(reportBefore);
    expect(serialized).not.toContain("SENSITIVE_CUSTOMER_PAYLOAD_DO_NOT_LEAK");
    expect(serialized).not.toContain("ANOTHER_PRIVATE_PAYLOAD");
    expect(serialized).not.toContain("subj-alice");
    expect(serialized).not.toContain("subj-bob");

    // PDPA/GDPR subject deletion
    expect(store.deleteSubject("tenant-a", "subj-alice")).toBe(1);
    const reportAfter = store.cadenceReport("tenant-a");
    expect(reportAfter.totalEvents).toBe(1);
    expect(reportAfter.traceIds).toEqual(["trace-002"]);
  });
});
