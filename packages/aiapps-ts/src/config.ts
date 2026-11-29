import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Ajv2020, type ValidateFunction } from "ajv/dist/2020.js";
import { parse as parseYaml } from "yaml";
import { ConfigError, PolicyViolationError, ResidencyError } from "./errors.js";

export type DataResidencyMode = "region_only" | "sg_only" | "geo" | "global";
export type TenancyMode = "pooled" | "multi_company" | "single";
export type ProfileKind = "standard" | "budget" | "strict";
export type InferenceScope = "global" | "geo" | "in_region";

export const RESTRICTED_RESIDENCY_MODES: ReadonlySet<string> = new Set([
  "region_only",
  "sg_only",
]);

export const RESTRICTED_MODEL_PREFIXES: readonly string[] = [
  "global.",
  "apac.",
  "us.",
  "eu.",
  "jp.",
  "au.",
];

export const BEDROCK_PROVIDER_PREFIXES: readonly string[] = [
  "amazon.",
  "anthropic.",
  "cohere.",
  "meta.",
  "mistral.",
  "ai21.",
  "stability.",
  "twelvelabs.",
  "deepseek.",
  "moonshotai.",
  "qwen.",
  "writer.",
  "luma.",
];

export interface LlmModelSpec {
  id: string;
  budget_usd_per_unit?: number;
}

export interface OnechConfig {
  version: 1;
  sdk_version?: string;
  customer: string;
  account_id?: string;
  aiapps: {
    profile: ProfileKind;
    hardened?: boolean;
    region: string;
    tenancy: {
      mode: TenancyMode;
      tenants?: "registry" | "static";
      group_map?: "entra" | "cognito" | "none";
      roles?: string[];
      byoa?: boolean;
    };
    llm: {
      inference: InferenceScope;
      sensitive?: InferenceScope;
      models: Record<string, LlmModelSpec>;
      budgets?: {
        per_tenant_usd_month?: number;
        max_usd_per_run?: number;
        max_usd_per_session?: number;
      };
      quota?: {
        enforce?: "server" | "none";
        tag?: string;
      };
    };
    auth: {
      mode: "cognito_native" | "cognito_federated" | "oidc_direct_api" | "m2m";
      idp?: {
        type: "oidc" | "saml";
        issuer: string;
      };
      role_claim?: string;
      group_claim?: string;
      role_map?: Record<string, string>;
      mfa?: "optional" | "required";
    };
    db: {
      engine: "rds_pg_18" | "aurora_pg_serverless_v2";
      instance_class?: string;
      min_acu?: number;
      max_acu?: number;
      proxy?: boolean;
      multi_az?: boolean;
    };
    storage?: {
      kms_key_arn?: string;
      bucket_prefix?: string;
    };
    knowledge?: {
      vectors?: "pgvector" | "s3_vectors";
      embed?: string;
      sources?: Array<"s3" | "web_crawler">;
    };
    guardrails?: {
      tier: "classic" | "standard";
      profile_id?: string;
    };
    docai?: {
      engine: "textract" | "vision_llm";
      preprocess?: Array<"rotate" | "tiff" | "zip">;
      field_threshold?: number;
    };
    hitl?: {
      review: "required" | "exceptions_only" | "none";
      quorum?: number;
    };
    jobs?: {
      timeout_minutes?: number;
      max_steps?: number;
      max_hops?: number;
      max_retries?: number;
    };
    sap?: {
      kind: "ecc_btp_proxy" | "s4_odata" | "b1";
      write_mode: "prefill" | "post";
      base_url_secret?: string;
      idempotency?: "document_id" | "set_id" | "run_id";
    };
    evals?: Record<string, unknown>;
    network?: {
      egress?: "customer_inspection_vpc" | "network_firewall" | "nat";
      vpc_id?: string;
      subnet_ids?: string[];
    };
    observability?: {
      log_retention_days?: number;
      pii?: "redact" | "none";
    };
    escape_hatches?: Array<{
      id: string;
      requirement_id: string;
      resource_type: string;
      reason: string;
    }>;
    apps: Array<{
      recipe: string;
      target?: string;
      review?: "required" | "exceptions_only" | "none";
    }>;
    environments?: Record<string, Record<string, unknown>>;
  };
  _provenance?: Record<string, string>;
}

export interface ResidencyCheckOptions {
  dataResidency?: DataResidencyMode;
  geoAllowed?: readonly string[];
  role?: string;
}

export interface LoadConfigOptions {
  schemaPath?: string;
  dataResidency?: DataResidencyMode;
  geoAllowed?: readonly string[];
}

const DEFAULT_SCHEMA_PATH = resolve(
  fileURLToPath(new URL("../../../contracts/v1/onech.schema.json", import.meta.url)),
);

const validatorCache = new Map<string, ValidateFunction>();

function getValidator(schemaPath: string): ValidateFunction {
  const resolved = resolve(schemaPath);
  const cached = validatorCache.get(resolved);
  if (cached) {
    return cached;
  }

  let schemaRaw: unknown;
  try {
    schemaRaw = JSON.parse(readFileSync(resolved, "utf-8"));
  } catch (err) {
    throw new ConfigError(`Unable to load JSON schema at ${resolved}: ${String(err)}`, {
      code: "ONECH_SCHEMA_LOAD_FAILED",
    });
  }

  const ajv = new Ajv2020({ allErrors: true, strict: false });
  ajv.addFormat("uri", /^https?:\/\/[^\s/$.?#].[^\s]*$/i);
  const validate = ajv.compile(schemaRaw as Record<string, unknown>);
  validatorCache.set(resolved, validate);
  return validate;
}

/**
 * Enforces AWS Bedrock-only provider allowlist and `region_only`/`sg_only` residency rules.
 */
export function assertBedrockResidency(
  modelId: string,
  options: ResidencyCheckOptions = {},
): void {
  const dataResidency = options.dataResidency ?? "region_only";
  const normalized = modelId.trim().toLowerCase();

  if (!normalized) {
    throw new ConfigError("Bedrock model identifier must be a non-empty string.", {
      code: "ONECH_MODEL_ID_EMPTY",
    });
  }

  // Detect restricted cross-region inference profile prefixes
  const matchedPrefix = RESTRICTED_MODEL_PREFIXES.find((prefix) =>
    normalized.startsWith(prefix),
  );

  if (matchedPrefix && RESTRICTED_RESIDENCY_MODES.has(dataResidency)) {
    const roleAllowed =
      matchedPrefix === "apac." &&
      options.role !== undefined &&
      (options.geoAllowed ?? []).includes(options.role);

    if (!roleAllowed) {
      throw new ResidencyError(
        `Model '${modelId}' uses cross-region prefix '${matchedPrefix}' which is forbidden under data_residency='${dataResidency}'.`,
        {
          code: "ONECH_RESIDENCY_VIOLATION",
          validValues: ["in-region AWS Bedrock model ID (e.g. anthropic.claude-sonnet-5)"],
          remediation:
            "Use an in-region AWS Bedrock model ID without global./apac./us./eu. prefixes.",
        },
      );
    }
  }

  // Strip known cross-region prefix (when permitted) and verify Bedrock provider prefix
  const unprefixed = matchedPrefix ? normalized.slice(matchedPrefix.length) : normalized;
  const isBedrockProvider = BEDROCK_PROVIDER_PREFIXES.some((provider) =>
    unprefixed.startsWith(provider),
  );

  if (!isBedrockProvider) {
    throw new PolicyViolationError(
      `Model '${modelId}' is not a recognized AWS Bedrock model identifier. Non-Bedrock LLM providers are forbidden at runtime.`,
      {
        code: "ONECH_NON_BEDROCK_MODEL_FORBIDDEN",
        validValues: [...BEDROCK_PROVIDER_PREFIXES],
        remediation: "Configure an AWS Bedrock model ID such as 'anthropic.claude-sonnet-5'.",
      },
    );
  }
}

function applyDefaults(raw: unknown): unknown {
  if (raw === null || typeof raw !== "object" || Array.isArray(raw)) {
    return raw;
  }
  const clone = structuredClone(raw) as Record<string, unknown>;
  const aiapps = clone["aiapps"];
  if (aiapps !== null && typeof aiapps === "object" && !Array.isArray(aiapps)) {
    const aiappsObj = aiapps as Record<string, unknown>;
    if (aiappsObj["region"] === undefined) {
      aiappsObj["region"] = "ap-southeast-1";
    }
    const tenancy = aiappsObj["tenancy"];
    if (tenancy === undefined) {
      aiappsObj["tenancy"] = { mode: "pooled" };
    } else if (tenancy !== null && typeof tenancy === "object" && !Array.isArray(tenancy)) {
      const tenancyObj = tenancy as Record<string, unknown>;
      if (tenancyObj["mode"] === undefined) {
        tenancyObj["mode"] = "pooled";
      }
    }
  }
  return clone;
}

/**
 * Validates a parsed configuration object against `contracts/v1/onech.schema.json`
 * and enforces pooled tenancy default, AWS Bedrock-only models, and residency rules.
 */
export function validateConfig(raw: unknown, options: LoadConfigOptions = {}): OnechConfig {
  const defaulted = applyDefaults(raw);
  const schemaPath = options.schemaPath ?? DEFAULT_SCHEMA_PATH;
  const validate = getValidator(schemaPath);

  if (!validate(defaulted)) {
    const details = (validate.errors ?? [])
      .map((err) => `${err.instancePath || "/"} ${err.message ?? "invalid"}`)
      .join("; ");
    throw new ConfigError(`onech.yaml schema validation failed: ${details}`, {
      code: "ONECH_CONFIG_SCHEMA_INVALID",
    });
  }

  const config = defaulted as OnechConfig;
  const dataResidency = options.dataResidency ?? "region_only";

  if (
    RESTRICTED_RESIDENCY_MODES.has(dataResidency) &&
    config.aiapps.llm.inference === "global"
  ) {
    throw new ResidencyError(
      `aiapps.llm.inference='global' is forbidden under data_residency='${dataResidency}'.`,
      {
        code: "ONECH_RESIDENCY_VIOLATION",
        validValues: ["in_region"],
        remediation: "Set aiapps.llm.inference to 'in_region' under region_only residency.",
      },
    );
  }

  for (const [role, spec] of Object.entries(config.aiapps.llm.models)) {
    assertBedrockResidency(spec.id, {
      dataResidency,
      geoAllowed: options.geoAllowed,
      role,
    });
  }

  if (config.aiapps.knowledge?.embed) {
    assertBedrockResidency(config.aiapps.knowledge.embed, {
      dataResidency,
      geoAllowed: options.geoAllowed,
      role: "embed",
    });
  }

  return config;
}

/**
 * Parses a YAML or JSON configuration string and validates it.
 */
export function parseConfig(content: string, options: LoadConfigOptions = {}): OnechConfig {
  let parsed: unknown;
  try {
    parsed = parseYaml(content);
  } catch (err) {
    throw new ConfigError(`Failed to parse configuration YAML/JSON: ${String(err)}`, {
      code: "ONECH_CONFIG_PARSE_ERROR",
    });
  }
  return validateConfig(parsed, options);
}

/**
 * Loads a `onech.yaml` or `onech.json` file from disk and validates it.
 */
export function loadConfig(filePath: string, options: LoadConfigOptions = {}): OnechConfig {
  let content: string;
  try {
    content = readFileSync(filePath, "utf-8");
  } catch (err) {
    throw new ConfigError(`Unable to read config file '${filePath}': ${String(err)}`, {
      code: "ONECH_CONFIG_READ_ERROR",
    });
  }
  return parseConfig(content, options);
}
