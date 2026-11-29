import * as cdk from "aws-cdk-lib";
import * as kms from "aws-cdk-lib/aws-kms";
import { Construct } from "constructs";
import {
  AgentConstruct,
  ChatEdge,
  ControlPlane,
  HardenedOverlay,
  Knowledge,
  RESTRICTED_RESIDENCY_MODES,
  assertBedrockModelResidency,
} from "./constructs.js";
import { ConfigError, ResidencyError } from "./errors.js";

const VALID_PROFILES: ReadonlySet<string> = new Set(["standard", "budget", "strict"]);
const VALID_TENANCY_MODES: ReadonlySet<string> = new Set([
  "pooled",
  "multi_company",
  "single",
]);

export const DEFAULT_ACTIVATED_CAPABILITIES: readonly string[] = [
  "core.knowledge",
  "core.agents",
  "core.chat_edge",
];

/** Flat jsii-safe props for `Solution`. */
export interface SolutionProps {
  readonly customer: string;
  readonly region?: string;
  readonly profile?: string;
  readonly tenancyMode?: string;
  readonly envName?: string;
  readonly dataResidency?: string;
  readonly activatedCapabilities?: readonly string[];
  readonly enableBda?: boolean;
  readonly hardened?: boolean;
  readonly primaryModel?: string;
  readonly embedModel?: string;
  readonly vectors?: string;
  readonly agentMaxTurns?: number;
  readonly agentMaxToolCallsPerTurn?: number;
  readonly agentAdmitsUntrustedContent?: boolean;
  readonly agentToolEffects?: readonly string[];
  readonly agentHasHitlGate?: boolean;
  readonly streamingChat?: boolean;
  readonly kmsKey?: kms.IKey;
  readonly sdkVersion?: string;
  readonly removalPolicy?: cdk.RemovalPolicy;
}

/**
 * Top-level jsii-safe `Solution` construct defaulting to `tenancyMode: "pooled"` (ADR 0001)
 * and wiring only activated capabilities with synth-time residency & authority invariants.
 */
export class Solution extends Construct {
  readonly customer: string;
  readonly region: string;
  readonly profile: string;
  readonly tenancyMode: string;
  readonly envName: string;
  readonly dataResidency: string;
  readonly activatedCapabilities: readonly string[];

  readonly controlPlane?: ControlPlane;
  readonly knowledge?: Knowledge;
  readonly agent?: AgentConstruct;
  readonly chatEdge?: ChatEdge;
  readonly hardenedOverlay?: HardenedOverlay;

  constructor(scope: Construct, id: string, props: SolutionProps) {
    super(scope, id);

    const region = props.region ?? "ap-southeast-1";
    const profile = props.profile ?? "standard";
    const tenancyMode = props.tenancyMode ?? "pooled";
    const envName = props.envName ?? "prod";
    const dataResidency = props.dataResidency ?? "region_only";
    const enableBda = props.enableBda ?? false;
    const hardened = props.hardened ?? false;
    const primaryModel = props.primaryModel ?? "anthropic.claude-sonnet-5";
    const sdkVersion = props.sdkVersion ?? "0.1.0";
    const removalPolicy = props.removalPolicy ?? cdk.RemovalPolicy.RETAIN;

    if (!VALID_PROFILES.has(profile)) {
      throw new ConfigError(`Invalid profile '${profile}'.`, "ONECH_CONFIG_INVALID");
    }
    if (!VALID_TENANCY_MODES.has(tenancyMode)) {
      throw new ConfigError(
        `Invalid tenancyMode '${tenancyMode}'.`,
        "ONECH_CONFIG_INVALID",
      );
    }
    if (enableBda && RESTRICTED_RESIDENCY_MODES.has(dataResidency)) {
      throw new ResidencyError(
        `Bedrock Data Automation (enableBda=true) is rejected under dataResidency='${dataResidency}' in region '${region}'.`,
        "ONECH_RESIDENCY_BDA_REJECTED",
      );
    }

    assertBedrockModelResidency(primaryModel, dataResidency);

    const capabilities = [
      ...new Set(props.activatedCapabilities ?? DEFAULT_ACTIVATED_CAPABILITIES),
    ].sort();
    const capSet = new Set(capabilities);

    this.customer = props.customer;
    this.region = region;
    this.profile = profile;
    this.tenancyMode = tenancyMode;
    this.envName = envName;
    this.dataResidency = dataResidency;
    this.activatedCapabilities = capabilities;

    const tags = cdk.Tags.of(this);
    tags.add("onech:customer", props.customer);
    tags.add("onech:env", envName);
    tags.add("onech:sdk-version", sdkVersion);
    tags.add("onech:tenancy-mode", tenancyMode);

    // 1. Pooled ControlPlane (default per ADR 0001; omitted for single / multi_company)
    if (tenancyMode === "pooled") {
      this.controlPlane = new ControlPlane(this, "ControlPlane", {
        customer: props.customer,
        envName,
        kmsKey: props.kmsKey,
        removalPolicy,
      });
    }

    const sharedKmsKey = props.kmsKey ?? this.controlPlane?.kmsKey;

    // 2. Knowledge (`core.knowledge`)
    if (capSet.has("core.knowledge")) {
      this.knowledge = new Knowledge(this, "Knowledge", {
        customer: props.customer,
        envName,
        vectors: props.vectors,
        embedModel: props.embedModel,
        dataResidency,
        kmsKey: sharedKmsKey,
        removalPolicy,
      });
    }

    // 3. AgentConstruct (`core.agents`)
    if (capSet.has("core.agents")) {
      this.agent = new AgentConstruct(this, "Agent", {
        customer: props.customer,
        envName,
        maxTurns: props.agentMaxTurns,
        maxToolCallsPerTurn: props.agentMaxToolCallsPerTurn,
        admitsUntrustedContent: props.agentAdmitsUntrustedContent,
        toolEffects: props.agentToolEffects,
        hasHitlGate: props.agentHasHitlGate,
        kmsKey: sharedKmsKey,
        removalPolicy,
      });
    }

    // 4. Streaming ChatEdge (`core.chat_edge`)
    if (capSet.has("core.chat_edge")) {
      this.chatEdge = new ChatEdge(this, "ChatEdge", {
        customer: props.customer,
        envName,
        streaming: props.streamingChat,
        kmsKey: sharedKmsKey,
        removalPolicy,
      });
    }

    // 5. HardenedOverlay (requires profile === "strict")
    if (hardened) {
      this.hardenedOverlay = new HardenedOverlay(this, "HardenedOverlay", {
        customer: props.customer,
        envName,
        profile,
        kmsKey: sharedKmsKey,
        removalPolicy,
      });
    }
  }
}
