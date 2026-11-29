import Ajv2020, { type ErrorObject, type ValidateFunction } from "ajv/dist/2020";

import customerSchema from "../../../../contracts/v1/customer.schema.json";
import depsSchema from "../../../../contracts/v1/deps.schema.json";
import policySchema from "../../../../contracts/v1/policy.schema.json";
import requirementsSchema from "../../../../contracts/v1/requirements.schema.json";
import stateSchema from "../../../../contracts/v1/state.schema.json";

export type Profile = "standard" | "budget" | "strict";
export type TenancyMode = "pooled" | "multi_company" | "single";
export type DataResidency = "region_only" | "sg_only" | "apac" | "global";
export type Sector = "general" | "bfsi" | "public_sector";
export type GeoAllowedCapability = "judge" | "guardrails";
export type RecipeKind =
  | "doc-ai-erp"
  | "website-chatbot"
  | "data-chat"
  | "rag-helpdesk"
  | "reconcile"
  | "kyc"
  | "sap-agent";
export type ReviewMode = "required" | "exceptions_only" | "none";
export type SapKind = "ecc_btp_proxy" | "s4_odata" | "b1";
export type SapWriteMode = "prefill" | "post";
export type RepoProvider =
  | "github"
  | "gitlab"
  | "bitbucket"
  | "codecommit"
  | "azure_devops";
export type RepoVisibility = "private" | "public";
export type DriftKind = "infra" | "requirement" | "schema" | "quality" | "cost";
export type DriftSeverity = "blocking" | "warning" | "info";
export type DependencyOwner = "customer" | "1cloudhub";
export type DependencyPhase = "pre_generate" | "pre_deploy";
export type LeafStatus = "unknown" | "provided" | "verified" | "waived";

export interface CustomerMetadata {
  customer_id: string;
  name: string;
  aws_account_id: string;
  region: string;
  sector?: Sector;
}

export interface AppRequirement {
  id?: string;
  recipe: RecipeKind;
  target?: string;
  review?: ReviewMode;
  languages?: string[];
}

export interface SapIntegration {
  kind: SapKind;
  write_mode: SapWriteMode;
  base_url_secret?: string;
}

export interface RepoRequirement {
  provider: RepoProvider;
  url: string;
  owner: string;
  visibility: RepoVisibility;
  default_branch: string;
}

export interface RequirementsConfig {
  apps: AppRequirement[];
  languages: string[];
  profile?: Profile;
  hardened?: boolean;
  tenancy_mode?: TenancyMode;
  evals_tier?: "poc" | "production";
  ai_enabled?: boolean;
  cloud?: string;
  execution_model?:
    | "bounded_dag"
    | "fixed_cap_agent"
    | "open_ended"
    | "autonomous_loop"
    | "dynamic_plan";
  integrations?: {
    sap?: SapIntegration;
  };
  repo?: RepoRequirement;
}

export interface PolicyConfig {
  data_residency: DataResidency;
  sector?: Sector;
  geo_allowed?: GeoAllowedCapability[];
  judge_models_allowed?: string[];
  models_signed_opt_in?: string[];
  models_with_transfer_assessment?: string[];
}

export interface DepsNode {
  id: string;
  kind: "requirement" | "capability" | "leaf";
  label: string;
  activated_by: string[];
}

export interface DepsEdge {
  from: string;
  to: string;
  kind?: "requires" | "activates";
}

export interface DepsLeaf {
  id: string;
  kind: "aws" | "external" | "data" | "human";
  phase: DependencyPhase;
  owner: DependencyOwner;
  role: string;
  status: LeafStatus;
  evidence: string | null;
  source:
    | "interview"
    | "scan"
    | "customer_run_scan"
    | "questionnaire"
    | "assumed_strict"
    | "compose";
  blocking: boolean;
  tags: string[];
  due_date: string | null;
  activated_by: string[];
  waiver?: {
    by: string;
    reason: string;
    waived_at: string;
  } | null;
}

export interface DepsGraph {
  schema: "onech.deps/1";
  content_hash?: string;
  nodes: DepsNode[];
  edges: DepsEdge[];
  leaves: DepsLeaf[];
}

export interface DriftItem {
  kind: DriftKind;
  path: string;
  severity: DriftSeverity;
  desired: unknown;
  observed: unknown;
  detected_by: string;
  owner: DependencyOwner;
  remediation: string;
}

export interface StateEnvelope {
  schema: "onech.state/1";
  customer: string;
  environment: string;
  git_sha: string;
  captured_at: string;
  content_hash: string;
  desired_ref: {
    onech_yaml_sha256: string;
    deps_json_sha256: string;
  };
  observed: {
    account?: Record<string, unknown>;
    stack?: Record<string, unknown>;
    pricing?: Record<string, unknown>;
    schemas?: Record<string, unknown>;
    quality?: Record<string, unknown>;
  };
  drift: DriftItem[];
}

export interface ValidationIssue {
  path: string;
  message: string;
  keyword: string;
}

export interface ValidationResult {
  valid: boolean;
  issues: ValidationIssue[];
}

export interface BlueprintBundle {
  customer: CustomerMetadata;
  requirements: RequirementsConfig;
  policy: PolicyConfig;
}

export interface BundleValidationResult {
  valid: boolean;
  customer: ValidationResult;
  requirements: ValidationResult;
  policy: ValidationResult;
  totalIssues: number;
}

const ISO_DATE_TIME_RE =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;

function isValidUri(value: string): boolean {
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" || parsed.protocol === "http:" || parsed.protocol === "ssh:";
  } catch {
    return false;
  }
}

function createAjv(): Ajv2020 {
  const ajv = new Ajv2020({
    allErrors: true,
    strict: false,
  });

  ajv.addFormat("uri", {
    type: "string",
    validate: isValidUri,
  });

  ajv.addFormat("date-time", {
    type: "string",
    validate: (value: string) =>
      ISO_DATE_TIME_RE.test(value) && !Number.isNaN(Date.parse(value)),
  });

  return ajv;
}

const ajv = createAjv();

const customerValidator = ajv.compile(customerSchema);
const requirementsValidator = ajv.compile(requirementsSchema);
const policyValidator = ajv.compile(policySchema);
const depsValidator = ajv.compile(depsSchema);
const stateValidator = ajv.compile(stateSchema);

function formatErrors(errors: ErrorObject[] | null | undefined): ValidationIssue[] {
  if (!errors || errors.length === 0) {
    return [];
  }
  return errors.map((err) => {
    const instancePath = err.instancePath ? err.instancePath.replace(/^\//, "").replace(/\//g, ".") : "(root)";
    const missingProp =
      err.keyword === "required" && typeof err.params?.missingProperty === "string"
        ? `.${err.params.missingProperty}`
        : "";
    const path = instancePath === "(root)" && missingProp ? missingProp.slice(1) : `${instancePath}${missingProp}`;
    return {
      path,
      message: err.message ?? "Schema validation failed",
      keyword: err.keyword,
    };
  });
}

function runValidator(validator: ValidateFunction, data: unknown): ValidationResult {
  const valid = Boolean(validator(data));
  return {
    valid,
    issues: valid ? [] : formatErrors(validator.errors),
  };
}

export function validateCustomer(data: unknown): ValidationResult {
  return runValidator(customerValidator, data);
}

export function validateRequirements(data: unknown): ValidationResult {
  return runValidator(requirementsValidator, data);
}

export function validatePolicy(data: unknown): ValidationResult {
  return runValidator(policyValidator, data);
}

export function validateDeps(data: unknown): ValidationResult {
  return runValidator(depsValidator, data);
}

export function validateState(data: unknown): ValidationResult {
  return runValidator(stateValidator, data);
}

export function validateBundle(bundle: BlueprintBundle): BundleValidationResult {
  const customer = validateCustomer(bundle.customer);
  const requirements = validateRequirements(bundle.requirements);
  const policy = validatePolicy(bundle.policy);
  const totalIssues = customer.issues.length + requirements.issues.length + policy.issues.length;

  return {
    valid: customer.valid && requirements.valid && policy.valid,
    customer,
    requirements,
    policy,
    totalIssues,
  };
}
