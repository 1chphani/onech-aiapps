import type {
  BlueprintBundle,
  DepsGraph,
  StateEnvelope,
} from "./contracts";

export interface BlueprintPreset {
  id: string;
  label: string;
  summary: string;
  badge: string;
  bundle: BlueprintBundle;
}

export const DEFAULT_LANGUAGES = [
  { value: "en", label: "English (en)" },
  { value: "th", label: "Thai (th)" },
  { value: "vi", label: "Vietnamese (vi)" },
  { value: "ms", label: "Malay (ms)" },
  { value: "id", label: "Indonesian (id)" },
  { value: "tl", label: "Tagalog (tl)" },
] as const;

export const BLUEPRINT_PRESETS: BlueprintPreset[] = [
  {
    id: "sg-bfsi-docai",
    label: "SG BFSI Doc-AI (strict, region-only)",
    summary:
      "Singapore regulated financial services document extraction with strict residency, mandatory review, and SAP S/4HANA prefill.",
    badge: "Strict · BFSI",
    bundle: {
      customer: {
        customer_id: "merlion-sg-bank",
        name: "Merlion Private Bank Singapore",
        aws_account_id: "123456789012",
        region: "ap-southeast-1",
        sector: "bfsi",
      },
      requirements: {
        apps: [
          {
            id: "ap-invoices",
            recipe: "doc-ai-erp",
            target: "sap-s4",
            review: "required",
          },
        ],
        languages: ["en"],
        profile: "strict",
        hardened: true,
        tenancy_mode: "pooled",
        execution_model: "bounded_dag",
        integrations: {
          sap: {
            kind: "s4_odata",
            write_mode: "prefill",
            base_url_secret: "arn:aws:secretsmanager:ap-southeast-1:123456789012:secret:sap/s4-odata", // pragma: allowlist secret
          },
        },
        repo: {
          provider: "github",
          url: "https://github.com/merlion-bank/aiapps-ap-invoices",
          owner: "merlion-bank",
          visibility: "private",
          default_branch: "main",
        },
      },
      policy: {
        data_residency: "region_only",
        sector: "bfsi",
        geo_allowed: [],
      },
    },
  },
  {
    id: "asean-regional-erp",
    label: "ASEAN regional ERP (standard, pooled)",
    summary:
      "Multi-language ASEAN invoice and purchase order pipeline with pooled tenancy, APAC routing for judge/guardrails, and SAP ECC BTP proxy.",
    badge: "Standard · Pooled",
    bundle: {
      customer: {
        customer_id: "straits-logistics",
        name: "Straits Regional Logistics",
        aws_account_id: "234567890123",
        region: "ap-southeast-1",
        sector: "general",
      },
      requirements: {
        apps: [
          {
            id: "asean-doc-erp",
            recipe: "doc-ai-erp",
            target: "sap-ecc",
            review: "exceptions_only",
          },
        ],
        languages: ["en", "th", "vi", "ms", "id"],
        profile: "standard",
        hardened: false,
        tenancy_mode: "pooled",
        execution_model: "bounded_dag",
        integrations: {
          sap: {
            kind: "ecc_btp_proxy",
            write_mode: "prefill",
            base_url_secret: "arn:aws:secretsmanager:ap-southeast-1:234567890123:secret:sap/ecc-btp", // pragma: allowlist secret
          },
        },
        repo: {
          provider: "github",
          url: "https://github.com/straits-logistics/onech-erp-docs",
          owner: "straits-logistics",
          visibility: "private",
          default_branch: "main",
        },
      },
      policy: {
        data_residency: "apac",
        sector: "general",
        geo_allowed: ["judge", "guardrails"],
      },
    },
  },
  {
    id: "budget-extraction-pilot",
    label: "Budget extraction pilot (budget)",
    summary:
      "Lean proof-of-value document extraction pilot in ap-southeast-1 with pooled tenancy and optional repository handover deferred.",
    badge: "Budget · Pilot",
    bundle: {
      customer: {
        customer_id: "kestrel-trading",
        name: "Kestrel Trading Co.",
        aws_account_id: "345678901234",
        region: "ap-southeast-1",
        sector: "general",
      },
      requirements: {
        apps: [
          {
            id: "pilot-docai",
            recipe: "doc-ai-erp",
            review: "exceptions_only",
          },
        ],
        languages: ["en", "tl"],
        profile: "budget",
        hardened: false,
        tenancy_mode: "pooled",
        execution_model: "bounded_dag",
      },
      policy: {
        data_residency: "region_only",
        sector: "general",
        geo_allowed: [],
      },
    },
  },
];

export const SAMPLE_DEPS_GRAPH: DepsGraph = {
  schema: "onech.deps/1",
  content_hash:
    "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
  nodes: [
    {
      id: "req:doc-ai-erp",
      kind: "requirement",
      label: "Document AI to ERP workflow",
      activated_by: ["apps[0].recipe=doc-ai-erp"],
    },
    {
      id: "cap:sap-s4-odata",
      kind: "capability",
      label: "SAP S/4HANA OData prefill connector",
      activated_by: ["integrations.sap.kind=s4_odata"],
    },
    {
      id: "cap:bedrock-sg",
      kind: "capability",
      label: "Amazon Bedrock ap-southeast-1 runtime",
      activated_by: ["policy.data_residency=region_only"],
    },
  ],
  edges: [
    { from: "req:doc-ai-erp", to: "cap:bedrock-sg", kind: "requires" },
    { from: "req:doc-ai-erp", to: "cap:sap-s4-odata", kind: "activates" },
  ],
  leaves: [
    {
      id: "leaf:repo-handover",
      kind: "external",
      phase: "pre_generate",
      owner: "customer",
      role: "Platform Engineer",
      status: "verified",
      evidence: "github.com/merlion-bank/aiapps-ap-invoices (branch protection active)",
      source: "scan",
      blocking: true,
      tags: ["repo", "ci"],
      due_date: "2026-12-05",
      activated_by: ["requirements.repo"],
    },
    {
      id: "leaf:sample-invoices-redacted",
      kind: "data",
      phase: "pre_generate",
      owner: "customer",
      role: "Finance Operations Lead",
      status: "unknown",
      evidence: null,
      source: "questionnaire",
      blocking: true,
      tags: ["docai", "golden-evals"],
      due_date: "2026-12-08",
      activated_by: ["apps[0].recipe=doc-ai-erp"],
    },
    {
      id: "leaf:bedrock-model-access",
      kind: "aws",
      phase: "pre_deploy",
      owner: "1cloudhub",
      role: "Cloud Solutions Architect",
      status: "verified",
      evidence: "ap-southeast-1 Bedrock model entitlements confirmed",
      source: "scan",
      blocking: true,
      tags: ["aws", "bedrock"],
      due_date: "2026-12-10",
      activated_by: ["policy.data_residency=region_only"],
    },
    {
      id: "leaf:sap-odata-secret",
      kind: "external",
      phase: "pre_deploy",
      owner: "customer",
      role: "SAP Basis Administrator",
      status: "unknown",
      evidence: null,
      source: "interview",
      blocking: true,
      tags: ["sap", "secrets"],
      due_date: "2026-12-12",
      activated_by: ["integrations.sap.kind=s4_odata"],
    },
    {
      id: "leaf:rds-pg18-subnet",
      kind: "aws",
      phase: "pre_deploy",
      owner: "1cloudhub",
      role: "Cloud Engineer",
      status: "unknown",
      evidence: null,
      source: "compose",
      blocking: true,
      tags: ["aws", "rds", "vpc"],
      due_date: "2026-12-12",
      activated_by: ["requirements.tenancy_mode=pooled"],
    },
    {
      id: "leaf:hitl-approver-roster",
      kind: "human",
      phase: "pre_deploy",
      owner: "customer",
      role: "AP Controller",
      status: "provided",
      evidence: "Cognito group ap-approvers mapped to 6 finance reviewers",
      source: "interview",
      blocking: false,
      tags: ["hitl", "auth"],
      due_date: "2026-12-14",
      activated_by: ["apps[0].review=required"],
    },
  ],
};

export const SAMPLE_STATE_ENVELOPE: StateEnvelope = {
  schema: "onech.state/1",
  customer: "merlion-sg-bank",
  environment: "staging",
  git_sha: "4b7f9c2a1d8e", // pragma: allowlist secret
  captured_at: "2026-11-29T09:15:00Z",
  content_hash:
    "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  desired_ref: {
    onech_yaml_sha256: "sha256:1111111111111111111111111111111111111111111111111111111111111111",
    deps_json_sha256: "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
  },
  observed: {
    account: { region: "ap-southeast-1", bedrock_enabled: true },
    stack: { lambda_arch: "arm64", rds_engine: "postgres-18.3-R2" },
    pricing: { monthly_estimate_usd: 412.5, staleness_days: 4 },
    schemas: { contracts_version: "v1", migrations_head: "0001_init_pgvector_and_graph" },
    quality: { golden_eval_pass_rate: 0.94, hitl_override_rate: 0.08 },
  },
  drift: [
    {
      kind: "infra",
      path: "rds.instance_class",
      severity: "warning",
      desired: "db.t4g.medium",
      observed: "db.t4g.small",
      detected_by: "aws-stack-probe",
      owner: "1cloudhub",
      remediation: "Scale RDS instance class to db.t4g.medium in staging CDK context.",
    },
    {
      kind: "requirement",
      path: "leaves.leaf:sap-odata-secret.status",
      severity: "blocking",
      desired: "verified",
      observed: "unknown",
      detected_by: "deps-gate",
      owner: "customer",
      remediation: "Provision SAP S/4HANA OData service credentials in AWS Secrets Manager.",
    },
    {
      kind: "schema",
      path: "db.tables.invoice_lines.tax_code",
      severity: "info",
      desired: "VARCHAR(16) NOT NULL",
      observed: "VARCHAR(16)",
      detected_by: "alembic-diff",
      owner: "1cloudhub",
      remediation: "Apply non-null constraint migration after backfilling legacy rows.",
    },
    {
      kind: "quality",
      path: "evals.doc_ai.line_item_f1",
      severity: "warning",
      desired: 0.96,
      observed: 0.94,
      detected_by: "golden-eval-runner",
      owner: "1cloudhub",
      remediation: "Add 15 multi-currency SG GST invoice samples to the golden evaluation set.",
    },
    {
      kind: "cost",
      path: "budget.monthly_usd",
      severity: "info",
      desired: 400,
      observed: 412.5,
      detected_by: "aws-pricing-estimator",
      owner: "customer",
      remediation: "Confirm +3.1% monthly variance or enable prompt caching on batch extraction.",
    },
  ],
};
