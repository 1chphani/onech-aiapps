import * as cdk from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";
import { describe, expect, it } from "vitest";
import {
  AgentConstruct,
  ChatEdge,
  HardenedOverlay,
  Knowledge,
  PolicyViolationError,
  ResidencyError,
  Solution,
} from "../index.js";

function makeStack(name = "TestStack"): cdk.Stack {
  const app = new cdk.App();
  return new cdk.Stack(app, name, {
    env: { account: "111122223333", region: "ap-southeast-1" },
  });
}

describe("@onech/aiapps-cdk constructs & invariants", () => {
  it("defaults Solution to tenancyMode='pooled' and synthesizes ControlPlane + tags", () => {
    const stack = makeStack("PooledDefaultStack");
    const sol = new Solution(stack, "Solution", {
      customer: "acme-sg",
      activatedCapabilities: ["core.knowledge", "core.agents", "core.chat_edge"],
    });

    expect(sol.tenancyMode).toBe("pooled");
    expect(sol.controlPlane).toBeDefined();
    expect(sol.knowledge).toBeDefined();
    expect(sol.agent).toBeDefined();
    expect(sol.chatEdge).toBeDefined();
    expect(sol.hardenedOverlay).toBeUndefined();

    const template = Template.fromStack(stack);
    template.hasResourceProperties("AWS::DynamoDB::Table", {
      TableName: "onech-acme-sg-prod-tenants",
      SSESpecification: { SSEEnabled: true, SSEType: "KMS" },
    });
    template.hasResourceProperties("AWS::Lambda::Function", {
      FunctionName: "onech-acme-sg-prod-agent",
      Runtime: "python3.14",
      Architectures: ["arm64"],
    });
    template.hasResourceProperties("AWS::Lambda::Url", {
      AuthType: "AWS_IAM",
      InvokeMode: "RESPONSE_STREAM",
    });
  });

  it("omits ControlPlane when tenancyMode='single'", () => {
    const stack = makeStack("SingleTenantStack");
    const sol = new Solution(stack, "Solution", {
      customer: "acme-sg",
      tenancyMode: "single",
      activatedCapabilities: ["core.knowledge"],
    });

    expect(sol.controlPlane).toBeUndefined();
    expect(sol.knowledge).toBeDefined();
    expect(sol.agent).toBeUndefined();

    const template = Template.fromStack(stack);
    template.resourceCountIs("AWS::DynamoDB::Table", 0);
  });

  it("rejects global.*, apac.*, us.*, eu.* and non-Bedrock models under region_only/sg_only", () => {
    for (const badModel of [
      "global.anthropic.claude-haiku-5",
      "apac.amazon.nova-pro-v1:0",
      "us.cohere.embed-multilingual-v3",
      "eu.amazon.titan-embed-text-v2:0",
    ]) {
      const stack = makeStack();
      expect(
        () =>
          new Knowledge(stack, "Knowledge", {
            customer: "acme-sg",
            envName: "prod",
            embedModel: badModel,
            dataResidency: "region_only",
          }),
      ).toThrow(ResidencyError);
    }

    const sgStack = makeStack();
    expect(
      () =>
        new Solution(sgStack, "Solution", {
          customer: "acme-sg",
          dataResidency: "sg_only",
          primaryModel: "apac.amazon.nova-pro-v1:0",
        }),
    ).toThrow(ResidencyError);

    const nonBedrockStack = makeStack();
    expect(
      () =>
        new Knowledge(nonBedrockStack, "Knowledge", {
          customer: "acme-sg",
          envName: "prod",
          embedModel: "openai/text-embedding-3-large",
          dataResidency: "region_only",
        }),
    ).toThrow(PolicyViolationError);

    const bdaStack = makeStack();
    expect(
      () =>
        new Solution(bdaStack, "Solution", {
          customer: "acme-sg",
          dataResidency: "region_only",
          enableBda: true,
        }),
    ).toThrow(ResidencyError);
  });

  it("enforces AgentConstruct untrusted-content and HITL outbound authority checks", () => {
    // Untrusted + write -> rejected
    expect(
      () =>
        new AgentConstruct(makeStack(), "Agent", {
          customer: "acme-sg",
          envName: "prod",
          admitsUntrustedContent: true,
          toolEffects: ["read", "write"],
        }),
    ).toThrow(PolicyViolationError);

    // Untrusted + outbound -> rejected
    expect(
      () =>
        new AgentConstruct(makeStack(), "Agent", {
          customer: "acme-sg",
          envName: "prod",
          admitsUntrustedContent: true,
          toolEffects: ["outbound"],
          hasHitlGate: true,
        }),
    ).toThrow(PolicyViolationError);

    // Trusted + outbound without HITL -> rejected
    expect(
      () =>
        new AgentConstruct(makeStack(), "Agent", {
          customer: "acme-sg",
          envName: "prod",
          admitsUntrustedContent: false,
          toolEffects: ["read", "outbound"],
          hasHitlGate: false,
        }),
    ).toThrow(PolicyViolationError);

    // Trusted + outbound with HITL -> allowed
    const okStack = makeStack();
    const agent = new AgentConstruct(okStack, "Agent", {
      customer: "acme-sg",
      envName: "prod",
      admitsUntrustedContent: false,
      toolEffects: ["read", "outbound"],
      hasHitlGate: true,
    });
    expect(agent.toolEffects).toEqual(["read", "outbound"]);
  });

  it("enforces HardenedOverlay profile === 'strict'", () => {
    expect(
      () =>
        new HardenedOverlay(makeStack(), "Hardened", {
          customer: "acme-sg",
          envName: "prod",
          profile: "standard",
        }),
    ).toThrow(PolicyViolationError);

    expect(
      () =>
        new Solution(makeStack(), "Solution", {
          customer: "acme-sg",
          profile: "budget",
          hardened: true,
        }),
    ).toThrow(PolicyViolationError);

    const strictStack = makeStack();
    const sol = new Solution(strictStack, "Solution", {
      customer: "acme-sg",
      profile: "strict",
      hardened: true,
      activatedCapabilities: ["core.knowledge"],
    });
    expect(sol.hardenedOverlay).toBeDefined();
    Template.fromStack(strictStack).hasResourceProperties("AWS::Logs::LogGroup", {
      LogGroupName: "/onech/acme-sg/prod/hardened-audit",
      RetentionInDays: 365,
    });
  });

  it("synthesizes ChatEdge with CloudFront OAC and deterministic templates across runs", () => {
    const stack1 = makeStack("DeterministicStack");
    new Solution(stack1, "Solution", {
      customer: "acme-sg",
      profile: "strict",
      hardened: true,
      activatedCapabilities: ["core.knowledge", "core.agents", "core.chat_edge"],
    });

    const stack2 = makeStack("DeterministicStack");
    new Solution(stack2, "Solution", {
      customer: "acme-sg",
      profile: "strict",
      hardened: true,
      activatedCapabilities: ["core.knowledge", "core.agents", "core.chat_edge"],
    });

    const t1 = Template.fromStack(stack1).toJSON();
    const t2 = Template.fromStack(stack2).toJSON();
    expect(t1).toEqual(t2);

    const edgeStack = makeStack("EdgeOnly");
    const edge = new ChatEdge(edgeStack, "ChatEdge", {
      customer: "acme-sg",
      envName: "prod",
      streaming: true,
    });
    expect(edge.streaming).toBe(true);
    Template.fromStack(edgeStack).resourceCountIs("AWS::CloudFront::Distribution", 1);
    Template.fromStack(edgeStack).resourceCountIs(
      "AWS::CloudFront::OriginAccessControl",
      1,
    );
  });
});
