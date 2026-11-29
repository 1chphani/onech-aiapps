import * as cdk from "aws-cdk-lib";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as iam from "aws-cdk-lib/aws-iam";
import * as kms from "aws-cdk-lib/aws-kms";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";
import { Construct } from "constructs";
import { ConfigError, PolicyViolationError, ResidencyError } from "./errors.js";

export const RESTRICTED_RESIDENCY_MODES: ReadonlySet<string> = new Set([
  "region_only",
  "sg_only",
]);

export const VALID_VECTOR_BACKENDS: ReadonlySet<string> = new Set([
  "s3_vectors",
  "pgvector",
]);

export const VALID_TOOL_EFFECTS: ReadonlySet<string> = new Set([
  "read",
  "write",
  "outbound",
]);

const RESTRICTED_MODEL_PREFIXES: readonly string[] = [
  "global.",
  "us.",
  "eu.",
  "apac.",
  "jp.",
  "au.",
];

const BEDROCK_PROVIDER_PREFIXES: readonly string[] = [
  "amazon.",
  "cohere.",
  "anthropic.",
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

const DEFAULT_AGENT_HANDLER =
  "def handler(event, context):\n    return {'statusCode': 200, 'body': 'agent-ok'}\n";

const DEFAULT_CHAT_HANDLER =
  "def handler(event, context):\n    return {'statusCode': 200, 'body': 'chat-ok'}\n";

/**
 * Deterministic lowercase hyphenated AWS resource naming helper.
 */
export function resourceName(customer: string, envName: string, purpose: string): string {
  const raw = `onech-${customer}-${envName}-${purpose}`.toLowerCase();
  const sanitized = raw.replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "");
  return sanitized.replace(/-{2,}/g, "-");
}

/**
 * Synth-time AWS Bedrock & residency enforcement matching Python `onech-aiapps-cdk`.
 */
export function assertBedrockModelResidency(
  modelId: string,
  dataResidency: string,
): void {
  const lower = modelId.trim().toLowerCase();
  if (!lower) {
    throw new ConfigError(
      "Bedrock model identifier must be a non-empty string.",
      "ONECH_KNOWLEDGE_EMBED_INVALID",
    );
  }

  const matchedGeoPrefix = RESTRICTED_MODEL_PREFIXES.find((prefix) =>
    lower.startsWith(prefix),
  );

  if (matchedGeoPrefix && RESTRICTED_RESIDENCY_MODES.has(dataResidency)) {
    throw new ResidencyError(
      `Model '${modelId}' violates dataResidency='${dataResidency}'. Cross-region (global.*/apac.*/us.*/eu.*) profiles are forbidden under region_only/sg_only.`,
      "ONECH_RESIDENCY_VIOLATION",
    );
  }

  const unprefixed = matchedGeoPrefix ? lower.slice(matchedGeoPrefix.length) : lower;
  const isBedrock = BEDROCK_PROVIDER_PREFIXES.some((provider) =>
    unprefixed.startsWith(provider),
  );
  if (!isBedrock) {
    throw new PolicyViolationError(
      `Model '${modelId}' is not a recognized AWS Bedrock model identifier.`,
      "ONECH_NON_BEDROCK_MODEL_FORBIDDEN",
    );
  }
}

function createKmsKey(
  scope: Construct,
  id: string,
  customer: string,
  envName: string,
  purpose: string,
  removalPolicy: cdk.RemovalPolicy,
): kms.Key {
  const key = new kms.Key(scope, id, {
    alias: `alias/${resourceName(customer, envName, purpose)}`,
    description: `1CloudHub AI apps CMK for ${customer} (${envName}, ${purpose})`,
    enableKeyRotation: true,
    removalPolicy,
  });

  const stack = cdk.Stack.of(scope);
  key.addToResourcePolicy(
    new iam.PolicyStatement({
      sid: "AllowCloudWatchLogsUseOfKey",
      principals: [new iam.ServicePrincipal(`logs.${stack.region}.amazonaws.com`)],
      actions: [
        "kms:Encrypt*",
        "kms:Decrypt*",
        "kms:ReEncrypt*",
        "kms:GenerateDataKey*",
        "kms:Describe*",
      ],
      resources: ["*"],
      conditions: {
        ArnLike: {
          "kms:EncryptionContext:aws:logs:arn": `arn:${stack.partition}:logs:${stack.region}:${stack.account}:log-group:*`,
        },
      },
    }),
  );

  return key;
}

function createLambdaExecutionRole(
  scope: Construct,
  id: string,
  logGroup: logs.ILogGroup,
): iam.Role {
  const role = new iam.Role(scope, id, {
    assumedBy: new iam.ServicePrincipal("lambda.amazonaws.com"),
  });
  role.addToPolicy(
    new iam.PolicyStatement({
      sid: "WriteOwnLogGroup",
      actions: ["logs:CreateLogStream", "logs:PutLogEvents"],
      resources: [`${logGroup.logGroupArn}:*`],
    }),
  );
  return role;
}

/** Flat jsii-safe props for `ControlPlane`. */
export interface ControlPlaneProps {
  readonly customer: string;
  readonly envName: string;
  readonly kmsKey?: kms.IKey;
  readonly removalPolicy?: cdk.RemovalPolicy;
}

/**
 * Pooled 1CloudHub Control Plane (tenant registry table + CMK, ADR 0001 default).
 */
export class ControlPlane extends Construct {
  readonly kmsKey: kms.IKey;
  readonly tenantRegistryTable: dynamodb.Table;

  constructor(scope: Construct, id: string, props: ControlPlaneProps) {
    super(scope, id);
    const removalPolicy = props.removalPolicy ?? cdk.RemovalPolicy.RETAIN;

    this.kmsKey =
      props.kmsKey ??
      createKmsKey(
        this,
        "ControlPlaneKey",
        props.customer,
        props.envName,
        "control-plane",
        removalPolicy,
      );

    this.tenantRegistryTable = new dynamodb.Table(this, "TenantRegistryTable", {
      tableName: resourceName(props.customer, props.envName, "tenants"),
      partitionKey: { name: "tenant_id", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      encryption: dynamodb.TableEncryption.CUSTOMER_MANAGED,
      encryptionKey: this.kmsKey,
      pointInTimeRecoverySpecification: { pointInTimeRecoveryEnabled: true },
      removalPolicy,
    });
  }
}

/** Flat jsii-safe props for `Knowledge`. */
export interface KnowledgeProps {
  readonly customer: string;
  readonly envName: string;
  readonly vectors?: string;
  readonly embedModel?: string;
  readonly dataResidency?: string;
  readonly kmsKey?: kms.IKey;
  readonly accessLogsBucket?: s3.IBucket;
  readonly removalPolicy?: cdk.RemovalPolicy;
}

/**
 * CMK-encrypted S3 Vectors / pgvector knowledge store with residency enforcement.
 */
export class Knowledge extends Construct {
  readonly vectors: string;
  readonly embedModel: string;
  readonly dataResidency: string;
  readonly kmsKey: kms.IKey;
  readonly vectorsBucket: s3.Bucket;
  readonly accessLogsBucket: s3.IBucket;

  constructor(scope: Construct, id: string, props: KnowledgeProps) {
    super(scope, id);

    const vectors = props.vectors ?? "s3_vectors";
    const embedModel = props.embedModel ?? "cohere.embed-multilingual-v3";
    const dataResidency = props.dataResidency ?? "region_only";
    const removalPolicy = props.removalPolicy ?? cdk.RemovalPolicy.RETAIN;

    if (!VALID_VECTOR_BACKENDS.has(vectors)) {
      throw new ConfigError(
        `Unsupported vectors backend '${vectors}'; expected 's3_vectors' or 'pgvector'.`,
        "ONECH_KNOWLEDGE_VECTORS_INVALID",
      );
    }

    assertBedrockModelResidency(embedModel, dataResidency);

    this.vectors = vectors;
    this.embedModel = embedModel;
    this.dataResidency = dataResidency;

    this.kmsKey =
      props.kmsKey ??
      createKmsKey(
        this,
        "KnowledgeKey",
        props.customer,
        props.envName,
        "knowledge",
        removalPolicy,
      );

    this.accessLogsBucket =
      props.accessLogsBucket ??
      new s3.Bucket(this, "VectorsAccessLogsBucket", {
        bucketName: resourceName(props.customer, props.envName, "vectors-access-logs"),
        blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
        encryption: s3.BucketEncryption.S3_MANAGED,
        enforceSSL: true,
        versioned: true,
        removalPolicy,
      });

    this.vectorsBucket = new s3.Bucket(this, "VectorsBucket", {
      bucketName: resourceName(props.customer, props.envName, "vectors"),
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.KMS,
      encryptionKey: this.kmsKey,
      bucketKeyEnabled: true,
      enforceSSL: true,
      versioned: true,
      serverAccessLogsBucket: this.accessLogsBucket,
      serverAccessLogsPrefix: "vectors-access-logs/",
      removalPolicy,
    });
  }
}

/** Flat jsii-safe props for `AgentConstruct`. */
export interface AgentConstructProps {
  readonly customer: string;
  readonly envName: string;
  readonly maxTurns?: number;
  readonly maxToolCallsPerTurn?: number;
  readonly admitsUntrustedContent?: boolean;
  readonly toolEffects?: readonly string[];
  readonly hasHitlGate?: boolean;
  readonly kmsKey?: kms.IKey;
  readonly removalPolicy?: cdk.RemovalPolicy;
}

/**
 * ARM64 Python 3.14 bounded agent Lambda enforcing agent authority checks at synth time.
 */
export class AgentConstruct extends Construct {
  readonly maxTurns: number;
  readonly maxToolCallsPerTurn: number;
  readonly admitsUntrustedContent: boolean;
  readonly toolEffects: readonly string[];
  readonly kmsKey: kms.IKey;
  readonly logGroup: logs.LogGroup;
  readonly role: iam.Role;
  readonly fn: lambda.Function;

  constructor(scope: Construct, id: string, props: AgentConstructProps) {
    super(scope, id);

    const maxTurns = props.maxTurns ?? 5;
    const maxToolCallsPerTurn = props.maxToolCallsPerTurn ?? 3;
    const admitsUntrustedContent = props.admitsUntrustedContent ?? true;
    const toolEffects = props.toolEffects ? [...props.toolEffects] : ["read"];
    const hasHitlGate = props.hasHitlGate ?? false;
    const removalPolicy = props.removalPolicy ?? cdk.RemovalPolicy.RETAIN;

    if (maxTurns < 1 || maxToolCallsPerTurn < 1) {
      throw new PolicyViolationError(
        "AgentConstruct requires maxTurns >= 1 and maxToolCallsPerTurn >= 1.",
        "ONECH_AGENT_LIMITS_INVALID",
      );
    }

    for (const effect of toolEffects) {
      if (!VALID_TOOL_EFFECTS.has(effect)) {
        throw new PolicyViolationError(
          `Invalid tool effect '${effect}' in AgentConstruct; expected one of read, write, outbound.`,
          "ONECH_AGENT_TOOL_EFFECT_REQUIRED",
        );
      }
    }

    if (
      admitsUntrustedContent &&
      toolEffects.some((e) => e === "write" || e === "outbound")
    ) {
      throw new PolicyViolationError(
        `AgentConstruct with admitsUntrustedContent=true cannot hold write or outbound tools (got [${toolEffects.join(", ")}]).`,
        "ONECH_AGENT_UNTRUSTED_TOOL_FORBIDDEN",
      );
    }

    if (toolEffects.includes("outbound") && !hasHitlGate) {
      throw new PolicyViolationError(
        "AgentConstruct with outbound tool effect requires hasHitlGate=true.",
        "ONECH_AGENT_OUTBOUND_REQUIRES_HITL",
      );
    }

    this.maxTurns = maxTurns;
    this.maxToolCallsPerTurn = maxToolCallsPerTurn;
    this.admitsUntrustedContent = admitsUntrustedContent;
    this.toolEffects = toolEffects;

    this.kmsKey =
      props.kmsKey ??
      createKmsKey(
        this,
        "AgentKey",
        props.customer,
        props.envName,
        "agent",
        removalPolicy,
      );

    this.logGroup = new logs.LogGroup(this, "AgentLogGroup", {
      logGroupName: `/onech/${props.customer}/${props.envName}/agent`,
      encryptionKey: this.kmsKey,
      retention: logs.RetentionDays.THREE_MONTHS,
      removalPolicy,
    });

    this.role = createLambdaExecutionRole(this, "AgentExecutionRole", this.logGroup);

    this.fn = new lambda.Function(this, "AgentFunction", {
      functionName: resourceName(props.customer, props.envName, "agent"),
      runtime: lambda.Runtime.PYTHON_3_14,
      architecture: lambda.Architecture.ARM_64,
      handler: "index.handler",
      code: lambda.Code.fromInline(DEFAULT_AGENT_HANDLER),
      role: this.role,
      logGroup: this.logGroup,
      timeout: cdk.Duration.seconds(60),
      memorySize: 512,
      environment: {
        ONECH_AGENT_MAX_TURNS: String(maxTurns),
        ONECH_AGENT_MAX_TOOL_CALLS_PER_TURN: String(maxToolCallsPerTurn),
        ONECH_AGENT_ADMITS_UNTRUSTED: String(admitsUntrustedContent),
        ONECH_AGENT_TOOL_EFFECTS: toolEffects.join(","),
      },
    });
  }
}

/** Flat jsii-safe props for `ChatEdge`. */
export interface ChatEdgeProps {
  readonly customer: string;
  readonly envName: string;
  readonly streaming?: boolean;
  readonly kmsKey?: kms.IKey;
  readonly removalPolicy?: cdk.RemovalPolicy;
}

/**
 * CloudFront OAC -> ARM64 Python 3.14 Lambda Function URL (outside VPC) for streaming chat.
 */
export class ChatEdge extends Construct {
  readonly streaming: boolean;
  readonly kmsKey: kms.IKey;
  readonly logGroup: logs.LogGroup;
  readonly role: iam.Role;
  readonly fn: lambda.Function;
  readonly functionUrl: lambda.FunctionUrl;
  readonly distribution: cloudfront.Distribution;

  constructor(scope: Construct, id: string, props: ChatEdgeProps) {
    super(scope, id);

    const streaming = props.streaming ?? true;
    const removalPolicy = props.removalPolicy ?? cdk.RemovalPolicy.RETAIN;
    this.streaming = streaming;

    this.kmsKey =
      props.kmsKey ??
      createKmsKey(
        this,
        "ChatEdgeKey",
        props.customer,
        props.envName,
        "chat-edge",
        removalPolicy,
      );

    this.logGroup = new logs.LogGroup(this, "ChatEdgeLogGroup", {
      logGroupName: `/onech/${props.customer}/${props.envName}/chat-edge`,
      encryptionKey: this.kmsKey,
      retention: logs.RetentionDays.THREE_MONTHS,
      removalPolicy,
    });

    this.role = createLambdaExecutionRole(this, "ChatEdgeExecutionRole", this.logGroup);

    // Intentionally outside VPC for low-latency streaming Lambda Function URL + CloudFront OAC
    this.fn = new lambda.Function(this, "ChatStreamFunction", {
      functionName: resourceName(props.customer, props.envName, "chat-stream"),
      runtime: lambda.Runtime.PYTHON_3_14,
      architecture: lambda.Architecture.ARM_64,
      handler: "index.handler",
      code: lambda.Code.fromInline(DEFAULT_CHAT_HANDLER),
      role: this.role,
      logGroup: this.logGroup,
      timeout: cdk.Duration.seconds(120),
      memorySize: 512,
      environment: {
        ONECH_CHAT_STREAMING: String(streaming),
      },
    });

    this.functionUrl = this.fn.addFunctionUrl({
      authType: lambda.FunctionUrlAuthType.AWS_IAM,
      invokeMode: streaming
        ? lambda.InvokeMode.RESPONSE_STREAM
        : lambda.InvokeMode.BUFFERED,
    });

    const origin = origins.FunctionUrlOrigin.withOriginAccessControl(this.functionUrl);

    this.distribution = new cloudfront.Distribution(this, "ChatDistribution", {
      comment: `1CloudHub streaming chat edge for ${props.customer} (${props.envName})`,
      defaultBehavior: {
        origin,
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
        cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
        originRequestPolicy:
          cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
      },
      minimumProtocolVersion: cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
    });
  }
}

/** Flat jsii-safe props for `HardenedOverlay`. */
export interface HardenedOverlayProps {
  readonly customer: string;
  readonly envName: string;
  readonly profile: string;
  readonly enableWaf?: boolean;
  readonly enablePrivateEndpoints?: boolean;
  readonly kmsKey?: kms.IKey;
  readonly removalPolicy?: cdk.RemovalPolicy;
}

/**
 * BFSI / strict-profile hardening overlay (requires `profile === "strict"`).
 */
export class HardenedOverlay extends Construct {
  readonly profile: string;
  readonly enableWaf: boolean;
  readonly enablePrivateEndpoints: boolean;
  readonly auditLogGroup: logs.LogGroup;

  constructor(scope: Construct, id: string, props: HardenedOverlayProps) {
    super(scope, id);

    if (props.profile !== "strict") {
      throw new PolicyViolationError(
        `HardenedOverlay requires profile='strict' (received '${props.profile}').`,
        "ONECH_HARDENED_REQUIRES_STRICT",
      );
    }

    const removalPolicy = props.removalPolicy ?? cdk.RemovalPolicy.RETAIN;
    this.profile = props.profile;
    this.enableWaf = props.enableWaf ?? true;
    this.enablePrivateEndpoints = props.enablePrivateEndpoints ?? true;

    const kmsKey =
      props.kmsKey ??
      createKmsKey(
        this,
        "HardenedKey",
        props.customer,
        props.envName,
        "hardened",
        removalPolicy,
      );

    this.auditLogGroup = new logs.LogGroup(this, "HardenedAuditLogGroup", {
      logGroupName: `/onech/${props.customer}/${props.envName}/hardened-audit`,
      encryptionKey: kmsKey,
      retention: logs.RetentionDays.ONE_YEAR,
      removalPolicy,
    });
  }
}
