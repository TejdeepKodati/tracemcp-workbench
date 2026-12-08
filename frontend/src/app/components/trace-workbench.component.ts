import { CommonModule } from '@angular/common';
import { Component, computed, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  InspectorTab,
  McpToolDefinition,
  ScenarioItem,
  TraceRun,
  TraceSpan,
} from '../models';

@Component({
  selector: 'app-trace-workbench',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="workbench" aria-label="Live Agent and Trace Waterfall">
      <form class="command-strip panel" (ngSubmit)="submitRun()">
        <div class="prompt-row">
          <label for="agent-task-input" class="sr-only">Operational task prompt</label>
          <input
            id="agent-task-input"
            type="text"
            class="task-input"
            name="taskPrompt"
            [ngModel]="taskPrompt()"
            (ngModelChange)="taskPrompt.set($event)"
            placeholder="Ask TraceMCP to triage a service incident, check deployment health, or validate a change window..."
            autocomplete="off"
          />

          <div class="command-actions">
            <label class="fault-toggle" title="Inject a retryable -32001 transport timeout on the first MCP tool call">
              <input
                type="checkbox"
                role="switch"
                [checked]="simulateFault()"
                (change)="onToggleFault($event)"
              />
              <span class="toggle-track" aria-hidden="true"></span>
              <span class="toggle-label">Simulate Transient Fault</span>
            </label>

            <button
              type="button"
              class="btn-secondary key-toggle-btn"
              [attr.aria-expanded]="showApiKey()"
              (click)="showApiKey.set(!showApiKey())"
            >
              {{ apiKey().trim() ? 'LLM Key Set' : 'LLM Key' }}
            </button>

            <button
              type="submit"
              class="btn-primary run-btn"
              [disabled]="running() || !taskPrompt().trim()"
            >
              @if (running()) {
                <span class="spinner" aria-hidden="true"></span>
                <span>Tracing...</span>
              } @else {
                <span>Run Agent</span>
              }
            </button>
          </div>
        </div>

        @if (showApiKey()) {
          <div class="key-drawer">
            <label for="optional-api-key" class="key-label">Optional OpenAI-Compatible API Key</label>
            <input
              id="optional-api-key"
              type="password"
              class="key-input mono"
              name="optionalApiKey"
              [ngModel]="apiKey()"
              (ngModelChange)="apiKey.set($event)"
              placeholder="Leave blank for zero-config deterministic MCP tool planner"
              autocomplete="off"
            />
          </div>
        }

        <div class="preset-row" role="group" aria-label="Curated SRE task presets">
          <span class="preset-caption">Presets</span>
          @for (item of scenarios(); track item.id) {
            <button
              type="button"
              class="preset-chip"
              [class.active]="taskPrompt().trim() === item.task"
              (click)="applyScenario(item)"
            >
              <span class="preset-cat">{{ item.category }}</span>
              <span>{{ item.label }}</span>
            </button>
          }
        </div>
      </form>

      @if (errorMessage()) {
        <div class="error-banner" role="alert">
          <span>{{ errorMessage() }}</span>
          <button type="button" class="btn-secondary" (click)="clearError.emit()">Dismiss</button>
        </div>
      }

      @if (loadingTraces() && traces().length === 0) {
        <div class="panel empty-state">
          <span class="spinner" aria-hidden="true"></span>
          <span>Loading trace waterfall telemetry...</span>
        </div>
      } @else if (activeRun(); as run) {
        <div class="split-workspace">
          <!-- Left Pane: Run History + Proportional Waterfall -->
          <div class="left-pane">
            <div class="panel run-history-panel">
              <div class="panel-header">
                <h2 class="panel-title">Recent Trace Runs</h2>
                <span class="badge badge-muted">{{ traces().length }} buffered</span>
              </div>
              <div class="run-list" role="listbox" aria-label="Trace run history">
                @for (item of traces(); track item.run_id) {
                  <button
                    type="button"
                    class="run-item"
                    role="option"
                    [attr.aria-selected]="item.run_id === run.run_id"
                    [class.selected]="item.run_id === run.run_id"
                    (click)="selectRun(item)"
                  >
                    <div class="run-item-top">
                      <span class="mono run-id">{{ item.run_id }}</span>
                      <span class="badge" [class]="runStatusBadgeClass(item.status)">
                        {{ runStatusLabel(item.status) }}
                      </span>
                      <span class="mono run-ms">{{ item.total_duration_ms | number: '1.1-1' }} ms</span>
                    </div>
                    <div class="run-item-task">{{ item.task }}</div>
                  </button>
                }
              </div>
            </div>

            <div class="panel waterfall-panel">
              <div class="panel-header">
                <div>
                  <h2 class="panel-title">Step Waterfall Timeline</h2>
                  <span class="waterfall-sub mono">
                    {{ run.spans.length }} spans &middot; {{ run.total_duration_ms | number: '1.1-1' }} ms total &middot; {{ run.mode }}
                  </span>
                </div>
                <span class="badge" [class]="runStatusBadgeClass(run.status)">
                  {{ runStatusLabel(run.status) }}
                </span>
              </div>

              <div class="waterfall-list" role="list" aria-label="Execution waterfall spans">
                @for (span of run.spans; track span.span_id) {
                  <button
                    type="button"
                    class="span-row"
                    [class.selected]="selectedSpan()?.span_id === span.span_id"
                    [attr.aria-pressed]="selectedSpan()?.span_id === span.span_id"
                    (click)="selectSpan(span)"
                  >
                    <div class="span-top">
                      <div class="span-identity">
                        <span class="kind-tag" [class]="'kind-' + span.kind">{{ kindLabel(span.kind) }}</span>
                        <span class="span-name">{{ span.step_name }}</span>
                      </div>
                      <span class="mono span-latency">{{ span.latency_ms | number: '1.2-2' }} ms</span>
                    </div>

                    <div class="waterfall-track" aria-hidden="true">
                      <div
                        class="waterfall-bar"
                        [class]="barClass(span)"
                        [style.left.%]="barLeftPct(span, run.total_duration_ms)"
                        [style.width.%]="barWidthPct(span, run.total_duration_ms)"
                      ></div>
                    </div>

                    <div class="span-meta">
                      <span class="badge" [class]="spanStatusBadgeClass(span.status)">
                        {{ span.status }}
                      </span>
                      @if (span.retry_count > 0) {
                        <span class="badge badge-warning">retry &times;{{ span.retry_count }}</span>
                      }
                      @if (span.kind === 'mcp_tool' || span.kind === 'retry') {
                        <span class="badge" [class]="span.schema_valid ? 'badge-success' : 'badge-danger'">
                          {{ span.schema_valid ? 'schema valid' : 'schema invalid' }}
                        </span>
                      }
                      <span class="mono span-offset">+{{ span.start_offset_ms | number: '1.1-1' }} ms</span>
                    </div>
                  </button>
                }
              </div>
            </div>
          </div>

          <!-- Right Pane: Tabbed JSON-RPC & Evidence Inspector -->
          <div class="panel right-pane">
            <div class="inspector-header">
              <div class="inspector-tabs" role="tablist" aria-label="Trace inspector views">
                <button
                  type="button"
                  role="tab"
                  class="tab-btn"
                  [attr.aria-selected]="inspectorTab() === 'payload'"
                  [class.active]="inspectorTab() === 'payload'"
                  (click)="inspectorTab.set('payload')"
                >
                  Span Payload
                </button>
                <button
                  type="button"
                  role="tab"
                  class="tab-btn"
                  [attr.aria-selected]="inspectorTab() === 'schema'"
                  [class.active]="inspectorTab() === 'schema'"
                  (click)="inspectorTab.set('schema')"
                >
                  Tool Schema
                </button>
                <button
                  type="button"
                  role="tab"
                  class="tab-btn"
                  [attr.aria-selected]="inspectorTab() === 'answer'"
                  [class.active]="inspectorTab() === 'answer'"
                  (click)="inspectorTab.set('answer')"
                >
                  Synthesized Answer
                </button>
              </div>

              @if (selectedSpan(); as span) {
                <div class="inspector-span-summary mono">
                  <span>{{ span.tool_name || span.kind }}</span>
                  <span>&middot;</span>
                  <span>{{ span.latency_ms | number: '1.2-2' }} ms</span>
                </div>
              }
            </div>

            <div class="inspector-body">
              @if (inspectorTab() === 'payload') {
                @if (selectedSpan(); as span) {
                  <div class="span-summary-box">
                    <div class="span-summary-top">
                      <strong>{{ span.step_name }}</strong>
                      <div class="span-summary-badges">
                        <span class="badge" [class]="spanStatusBadgeClass(span.status)">{{ span.status }}</span>
                        @if (span.retry_count > 0) {
                          <span class="badge badge-warning">attempt +{{ span.retry_count }}</span>
                        }
                      </div>
                    </div>
                    <p class="span-summary-text">{{ span.summary }}</p>
                  </div>

                  @if (span.jsonrpc_request || span.jsonrpc_response) {
                    <div class="wire-grid">
                      <div class="wire-section">
                        <div class="wire-label-row">
                          <span class="wire-label">JSON-RPC 2.0 Request (tools/call)</span>
                          <button
                            type="button"
                            class="btn-secondary copy-btn"
                            (click)="copyJson(span.jsonrpc_request, 'req')"
                          >
                            {{ copiedKey() === 'req' ? 'Copied' : 'Copy JSON' }}
                          </button>
                        </div>
                        <pre class="code-block">{{ formatJson(span.jsonrpc_request) }}</pre>
                      </div>

                      <div class="wire-section">
                        <div class="wire-label-row">
                          <span class="wire-label">JSON-RPC 2.0 Response</span>
                          <button
                            type="button"
                            class="btn-secondary copy-btn"
                            (click)="copyJson(span.jsonrpc_response, 'res')"
                          >
                            {{ copiedKey() === 'res' ? 'Copied' : 'Copy JSON' }}
                          </button>
                        </div>
                        <pre class="code-block">{{ formatJson(span.jsonrpc_response) }}</pre>
                      </div>
                    </div>
                  } @else {
                    <div class="non-rpc-note">
                      <p>
                        This <strong>{{ span.kind }}</strong> span coordinates execution inside the TraceMCP orchestrator.
                        Select an <span class="mono">MCP</span> or <span class="mono">RETRY</span> span in the waterfall to inspect raw JSON-RPC 2.0 wire frames,
                        or view the grounded output below.
                      </p>
                      <button
                        type="button"
                        class="btn-secondary"
                        (click)="inspectorTab.set('answer')"
                      >
                        Open Synthesized Answer &amp; SQL Evidence
                      </button>
                    </div>
                  }
                }
              }

              @if (inspectorTab() === 'schema') {
                <div class="schema-panel">
                  <div class="schema-selector-bar">
                    <span class="wire-label">Inspect Tool Input Schema</span>
                    <div class="schema-pills">
                      @for (t of tools(); track t.name) {
                        <button
                          type="button"
                          class="schema-pill mono"
                          [class.active]="activeSchemaTool()?.name === t.name"
                          (click)="manualSchemaToolName.set(t.name)"
                        >
                          {{ t.name }}
                        </button>
                      }
                    </div>
                  </div>

                  @if (activeSchemaTool(); as tool) {
                    <div class="tool-meta-card">
                      <div class="tool-meta-top">
                        <span class="mono tool-meta-name">{{ tool.name }}</span>
                        <span class="badge badge-success">JSON Schema Draft</span>
                      </div>
                      <p class="tool-meta-desc">{{ tool.description }}</p>
                    </div>
                    <pre class="code-block">{{ formatJson(tool.inputSchema) }}</pre>
                  } @else {
                    <p class="muted-note">No MCP tool schema metadata loaded yet.</p>
                  }
                </div>
              }

              @if (inspectorTab() === 'answer') {
                <div class="answer-panel">
                  <div class="answer-box">
                    <div class="wire-label-row">
                      <span class="wire-label">Evidence-Grounded Operational Recommendation</span>
                      <span class="badge badge-amber">{{ run.mode }} mode</span>
                    </div>
                    <pre class="answer-prose">{{ run.final_answer }}</pre>
                  </div>

                  @if (run.evidence.deployment_health?.length) {
                    <div class="evidence-section">
                      <h3 class="evidence-heading">SQLite Deployment &amp; Incident Telemetry</h3>
                      @for (dh of run.evidence.deployment_health; track dh.service_name) {
                        <div class="evidence-card">
                          <div class="evidence-card-top">
                            <span class="mono"><strong>{{ dh.service_name }}</strong> ({{ dh.tier }})</span>
                            <span
                              class="badge"
                              [class]="
                                dh.rollout_health_status === 'healthy'
                                  ? 'badge-success'
                                  : dh.rollout_health_status === 'degraded'
                                    ? 'badge-warning'
                                    : 'badge-danger'
                              "
                            >
                              {{ dh.rollout_health_status }}
                            </span>
                          </div>
                          @if (dh.latest_deployment; as dep) {
                            <div class="kv-grid mono">
                              <div><span>Version</span><strong>{{ dep.version }} ({{ dep.git_sha }})</strong></div>
                              <div><span>Error Rate</span><strong>{{ dep.error_rate_pct }}%</strong></div>
                              <div><span>p99 Latency</span><strong>{{ dep.p99_latency_ms }} ms</strong></div>
                              <div><span>Consumer Lag</span><strong>{{ dep.consumer_lag }}</strong></div>
                              <div><span>Pods Ready</span><strong>{{ dep.pods_ready }}</strong></div>
                              @if (dh.slo) {
                                <div><span>Error Budget</span><strong>{{ dh.slo.error_budget_remaining_pct }}%</strong></div>
                              }
                            </div>
                          }
                          @if (dh.active_incidents.length) {
                            <div class="incident-list">
                              @for (inc of dh.active_incidents; track inc.incident_id) {
                                <div class="incident-row">
                                  <span class="badge badge-danger">{{ inc.incident_id }} &middot; {{ inc.severity }}</span>
                                  <span>{{ inc.title }}</span>
                                </div>
                              }
                            </div>
                          }
                        </div>
                      }
                    </div>
                  }

                  @if (run.evidence.policy_evaluations?.length) {
                    <div class="evidence-section">
                      <h3 class="evidence-heading">Change Window Policy Verdict</h3>
                      @for (pol of run.evidence.policy_evaluations; track $index) {
                        <div class="evidence-card">
                          <div class="evidence-card-top">
                            <span class="mono"><strong>{{ pol.policy_id }}</strong> &middot; {{ pol.tier }} &middot; {{ pol.day_of_week }} {{ pol.utc_hour }}:00 UTC</span>
                            <span class="badge" [class]="pol.allowed ? 'badge-success' : 'badge-danger'">
                              {{ pol.allowed ? 'ALLOWED' : 'BLOCKED' }}
                            </span>
                          </div>
                          <ul class="reason-list">
                            @for (r of pol.reasons; track r) {
                              <li>{{ r }}</li>
                            }
                          </ul>
                        </div>
                      }
                    </div>
                  }

                  @if (run.evidence.playbook_matches?.length) {
                    <div class="evidence-section">
                      <h3 class="evidence-heading">Matched SRE Playbooks</h3>
                      @for (pb of run.evidence.playbook_matches; track pb.playbook + pb.section) {
                        <div class="evidence-card">
                          <div class="evidence-card-top">
                            <span class="mono"><strong>{{ pb.playbook }}</strong> &rsaquo; {{ pb.section }}</span>
                            <span class="badge badge-muted">score {{ pb.score }}</span>
                          </div>
                          <pre class="playbook-snippet">{{ pb.content }}</pre>
                        </div>
                      }
                    </div>
                  }

                  @if (run.evidence.services?.length) {
                    <div class="evidence-section">
                      <h3 class="evidence-heading">Catalog Services Inspected</h3>
                      <div class="table-wrap">
                        <table class="mini-table">
                          <thead>
                            <tr>
                              <th>Service</th>
                              <th>Tier</th>
                              <th>Owner</th>
                              <th>Status</th>
                              <th>p99</th>
                              <th>Budget</th>
                            </tr>
                          </thead>
                          <tbody>
                            @for (svc of run.evidence.services; track svc.name) {
                              <tr>
                                <td data-label="Service" class="mono">{{ svc.name }}</td>
                                <td data-label="Tier" class="mono">{{ svc.tier }}</td>
                                <td data-label="Owner">{{ svc.owner_team }}</td>
                                <td data-label="Status">
                                  <span class="badge" [class]="svc.status === 'healthy' ? 'badge-success' : 'badge-warning'">
                                    {{ svc.status }}
                                  </span>
                                </td>
                                <td data-label="p99" class="mono">{{ svc.current_p99_ms ?? '-' }} ms</td>
                                <td data-label="Budget" class="mono">{{ svc.error_budget_remaining_pct ?? '-' }}%</td>
                              </tr>
                            }
                          </tbody>
                        </table>
                      </div>
                    </div>
                  }
                </div>
              }
            </div>
          </div>
        </div>
      }
    </section>
  `,
})
export class TraceWorkbenchComponent {
  readonly traces = input.required<TraceRun[]>();
  readonly scenarios = input.required<ScenarioItem[]>();
  readonly tools = input.required<McpToolDefinition[]>();
  readonly loadingTraces = input<boolean>(false);
  readonly running = input<boolean>(false);
  readonly errorMessage = input<string | null>(null);
  readonly selectedRunId = input<string | null>(null);

  readonly runRequested = output<{ task: string; simulateFault: boolean; apiKey: string | null }>();
  readonly runSelected = output<string>();
  readonly clearError = output<void>();

  readonly taskPrompt = signal<string>(
    'Can we ship a Tier-0 auth-service rollout on Friday at 15:00 UTC?'
  );
  readonly simulateFault = signal<boolean>(false);
  readonly showApiKey = signal<boolean>(false);
  readonly apiKey = signal<string>('');
  readonly inspectorTab = signal<InspectorTab>('payload');
  readonly selectedSpanId = signal<string | null>(null);
  readonly manualSchemaToolName = signal<string | null>(null);
  readonly copiedKey = signal<'req' | 'res' | null>(null);

  readonly activeRun = computed<TraceRun | null>(() => {
    const list = this.traces();
    if (!list.length) return null;
    const requestedId = this.selectedRunId();
    return list.find((t) => t.run_id === requestedId) ?? list[0];
  });

  readonly selectedSpan = computed<TraceSpan | null>(() => {
    const run = this.activeRun();
    if (!run || !run.spans.length) return null;
    const chosenId = this.selectedSpanId();
    const match = chosenId ? run.spans.find((s) => s.span_id === chosenId) : undefined;
    if (match) return match;
    return (
      run.spans.find((s) => s.kind === 'retry') ??
      run.spans.find((s) => s.kind === 'mcp_tool') ??
      run.spans[0]
    );
  });

  readonly activeSchemaTool = computed<McpToolDefinition | null>(() => {
    const allTools = this.tools();
    if (!allTools.length) return null;
    const manual = this.manualSchemaToolName();
    if (manual) {
      return allTools.find((t) => t.name === manual) ?? allTools[0];
    }
    const spanTool = this.selectedSpan()?.tool_name;
    if (spanTool) {
      return allTools.find((t) => t.name === spanTool) ?? allTools[0];
    }
    return allTools[0];
  });

  onToggleFault(event: Event): void {
    const target = event.target as HTMLInputElement;
    this.simulateFault.set(target.checked);
  }

  applyScenario(item: ScenarioItem): void {
    this.taskPrompt.set(item.task);
    this.simulateFault.set(item.recommended_fault_injection);
    this.clearError.emit();
  }

  submitRun(): void {
    const cleanTask = this.taskPrompt().trim();
    if (!cleanTask || this.running()) return;
    this.selectedSpanId.set(null);
    this.manualSchemaToolName.set(null);
    this.runRequested.emit({
      task: cleanTask,
      simulateFault: this.simulateFault(),
      apiKey: this.apiKey().trim() || null,
    });
  }

  selectRun(run: TraceRun): void {
    this.selectedSpanId.set(null);
    this.manualSchemaToolName.set(null);
    this.runSelected.emit(run.run_id);
  }

  selectSpan(span: TraceSpan): void {
    this.selectedSpanId.set(span.span_id);
    if (span.tool_name) {
      this.manualSchemaToolName.set(span.tool_name);
    }
  }

  kindLabel(kind: TraceSpan['kind']): string {
    switch (kind) {
      case 'planner':
        return 'PLAN';
      case 'mcp_tool':
        return 'MCP';
      case 'retry':
        return 'RETRY';
      case 'synthesizer':
        return 'SYNTH';
    }
  }

  runStatusLabel(status: TraceRun['status']): string {
    switch (status) {
      case 'completed':
        return 'completed';
      case 'completed_with_retries':
        return 'recovered';
      case 'failed':
        return 'failed';
    }
  }

  runStatusBadgeClass(status: TraceRun['status']): string {
    switch (status) {
      case 'completed':
        return 'badge-success';
      case 'completed_with_retries':
        return 'badge-warning';
      case 'failed':
        return 'badge-danger';
    }
  }

  spanStatusBadgeClass(status: TraceSpan['status']): string {
    switch (status) {
      case 'success':
        return 'badge-success';
      case 'retried':
      case 'recovered':
        return 'badge-warning';
      case 'error':
        return 'badge-danger';
    }
  }

  barClass(span: TraceSpan): string {
    if (span.status === 'error') return 'bar-danger';
    if (span.kind === 'retry' || span.status === 'retried' || span.status === 'recovered') {
      return 'bar-warning';
    }
    if (span.kind === 'planner' || span.kind === 'synthesizer') {
      return 'bar-amber';
    }
    return 'bar-success';
  }

  barLeftPct(span: TraceSpan, totalMs: number): number {
    const safeTotal = Math.max(totalMs, 1);
    const pct = (span.start_offset_ms / safeTotal) * 100;
    return Math.min(Math.max(pct, 0), 96);
  }

  barWidthPct(span: TraceSpan, totalMs: number): number {
    const safeTotal = Math.max(totalMs, 1);
    const left = this.barLeftPct(span, safeTotal);
    const rawWidth = Math.max((span.latency_ms / safeTotal) * 100, 3.5);
    return Math.min(rawWidth, 100 - left);
  }

  formatJson(value: unknown): string {
    return JSON.stringify(value ?? {}, null, 2);
  }

  copyJson(value: unknown, key: 'req' | 'res'): void {
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      navigator.clipboard.writeText(this.formatJson(value)).catch(() => undefined);
      this.copiedKey.set(key);
      setTimeout(() => {
        if (this.copiedKey() === key) this.copiedKey.set(null);
      }, 1500);
    }
  }
}
