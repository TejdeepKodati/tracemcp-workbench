export type ActiveView = 'trace' | 'catalog' | 'evals';
export type InspectorTab = 'payload' | 'schema' | 'answer';

export interface HealthResponse {
  status: string;
  service: string;
  mcp_server: string;
  protocol: string;
  tools_count: number;
  db_backend: string;
  db_path: string;
  active_db: string;
  default_mode: 'deterministic' | 'llm';
}

export interface McpToolDefinition {
  name: string;
  title: string;
  description: string;
  annotations?: {
    readOnlyHint?: boolean;
    idempotentHint?: boolean;
  };
  inputSchema: Record<string, unknown>;
  sampleArguments?: Record<string, unknown>;
}

export interface McpToolsResponse {
  server: string;
  protocol: string;
  tools: McpToolDefinition[];
}

export interface McpCallResponse {
  tool_name: string;
  jsonrpc_request: Record<string, unknown>;
  jsonrpc_response: Record<string, unknown>;
  structured_content: Record<string, unknown> | null;
  schema_valid: boolean;
  is_error: boolean;
  retryable: boolean;
  latency_ms: number;
}

export interface ScenarioItem {
  id: string;
  label: string;
  category: string;
  task: string;
  recommended_fault_injection: boolean;
}

export interface TraceSpan {
  span_id: string;
  parent_id: string | null;
  step_name: string;
  kind: 'planner' | 'mcp_tool' | 'retry' | 'synthesizer';
  tool_name: string | null;
  jsonrpc_request: Record<string, unknown> | null;
  jsonrpc_response: Record<string, unknown> | null;
  status: 'success' | 'retried' | 'recovered' | 'error';
  latency_ms: number;
  start_offset_ms: number;
  retry_count: number;
  schema_valid: boolean;
  summary: string;
}

export interface ServiceEvidence {
  name: string;
  tier: string;
  owner_team: string;
  status: string;
  current_availability?: number;
  current_p99_ms?: number;
  error_budget_remaining_pct?: number;
  dependencies?: string[];
}

export interface DeploymentHealthEvidence {
  service_name: string;
  tier: string;
  rollout_health_status: string;
  latest_deployment?: {
    deploy_id: string;
    version: string;
    git_sha: string;
    minutes_ago: number;
    error_rate_pct: number;
    p99_latency_ms: number;
    consumer_lag: number;
    pods_ready: string;
  };
  previous_healthy_deployment?: {
    version: string;
    git_sha: string;
    error_rate_pct: number;
  } | null;
  active_incidents: Array<{
    incident_id: string;
    severity: string;
    status: string;
    title: string;
  }>;
  slo?: {
    current_availability: number;
    availability_target: number;
    error_budget_remaining_pct: number;
  };
  recommended_action: string;
}

export interface PolicyEvaluationEvidence {
  allowed: boolean;
  policy_id: string;
  tier: string;
  day_of_week: string;
  utc_hour: number;
  open_sev1: boolean;
  error_budget_pct: number;
  requires_approval_from: string[];
  reasons: string[];
}

export interface PlaybookMatchEvidence {
  playbook: string;
  title: string;
  section: string;
  score: number;
  content: string;
}

export interface TraceRun {
  run_id: string;
  task: string;
  mode: 'deterministic' | 'llm';
  created_at: string;
  final_answer: string;
  total_duration_ms: number;
  status: 'completed' | 'completed_with_retries' | 'failed';
  spans: TraceSpan[];
  evidence: {
    services?: ServiceEvidence[];
    deployment_health?: DeploymentHealthEvidence[];
    policy_evaluations?: PolicyEvaluationEvidence[];
    playbook_matches?: PlaybookMatchEvidence[];
  };
}

export interface EvalAssertion {
  label: string;
  passed: boolean;
  detail: string;
}

export interface EvalCase {
  case_id: string;
  name: string;
  category: string;
  expected_tools: string[];
  actual_tools: string[];
  passed: boolean;
  schema_compliant: boolean;
  latency_ms: number;
  assertions: EvalAssertion[];
}

export interface EvalReport {
  executed_at: string;
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  pass_rate_pct: number;
  tool_precision_pct: number;
  schema_validity_rate_pct: number;
  avg_latency_ms: number;
  cases: EvalCase[];
}
