import { CommonModule } from '@angular/common';
import { Component, computed, effect, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { McpCallResponse, McpToolDefinition } from '../models';

@Component({
  selector: 'app-mcp-catalog',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="catalog-layout" aria-label="MCP Tool Catalog and Playground">
      <div class="panel tool-list-pane">
        <div class="panel-header">
          <h2 class="panel-title">Registered MCP Tools</h2>
          <span class="badge badge-muted">{{ tools().length }} active</span>
        </div>

        <div class="tool-list" role="listbox" aria-label="Available MCP tools">
          @for (tool of tools(); track tool.name) {
            <button
              type="button"
              role="option"
              class="tool-item"
              [class.selected]="selectedTool()?.name === tool.name"
              [attr.aria-selected]="selectedTool()?.name === tool.name"
              (click)="selectTool(tool)"
            >
              <div class="tool-item-top">
                <span class="mono tool-item-name">{{ tool.name }}</span>
                @if (tool.annotations?.readOnlyHint) {
                  <span class="badge badge-muted">read-only</span>
                }
              </div>
              <div class="tool-item-title">{{ tool.title }}</div>
              <div class="tool-item-desc">{{ tool.description }}</div>
            </button>
          }
        </div>
      </div>

      @if (selectedTool(); as tool) {
        <div class="playground-pane">
          <div class="panel">
            <div class="panel-header">
              <div>
                <h2 class="panel-title mono">{{ tool.name }}</h2>
                <span class="tool-subtitle">{{ tool.description }}</span>
              </div>
              <span class="badge badge-success">JSON Schema</span>
            </div>

            <div class="playground-body">
              <div class="schema-section">
                <div class="section-label">Input JSON Schema (tools/list)</div>
                <pre class="code-block schema-block">{{ formatJson(tool.inputSchema) }}</pre>
              </div>

              <div class="editor-section">
                <div class="editor-top">
                  <label for="mcp-args-editor" class="section-label">Arguments JSON (tools/call)</label>
                  <div class="editor-helpers">
                    <button type="button" class="btn-secondary small-btn" (click)="resetSample(tool)">
                      Reset Sample
                    </button>
                    <button type="button" class="btn-secondary small-btn" (click)="loadInvalidSample(tool)">
                      Test Invalid Params
                    </button>
                  </div>
                </div>

                <textarea
                  id="mcp-args-editor"
                  class="args-textarea mono"
                  rows="7"
                  [ngModel]="argsText()"
                  (ngModelChange)="argsText.set($event)"
                  spellcheck="false"
                ></textarea>

                @if (parseError()) {
                  <div class="error-banner" role="alert">
                    <span>{{ parseError() }}</span>
                  </div>
                }

                <div class="invoke-bar">
                  <label class="checkbox-label">
                    <input
                      type="checkbox"
                      [checked]="simulateFault()"
                      (change)="onFaultToggle($event)"
                    />
                    <span>Simulate -32001 transient fault</span>
                  </label>

                  <button
                    type="button"
                    class="btn-primary"
                    [disabled]="calling()"
                    (click)="invokeTool(tool)"
                  >
                    @if (calling()) {
                      <span class="spinner" aria-hidden="true"></span>
                      <span>Calling...</span>
                    } @else {
                      <span>Invoke tools/call</span>
                    }
                  </button>
                </div>
              </div>
            </div>
          </div>

          @if (callError()) {
            <div class="error-banner" role="alert">
              <span>{{ callError() }}</span>
            </div>
          }

          @if (lastResponse(); as resp) {
            <div class="panel">
              <div class="panel-header">
                <h3 class="panel-title">Live JSON-RPC 2.0 Wire Exchange</h3>
                <div class="wire-badges">
                  <span class="badge" [class]="resp.schema_valid ? 'badge-success' : 'badge-danger'">
                    {{ resp.schema_valid ? 'schema valid' : 'schema rejected' }}
                  </span>
                  <span class="badge" [class]="resp.is_error ? 'badge-danger' : 'badge-success'">
                    {{ resp.is_error ? 'error' : 'ok' }}
                  </span>
                  <span class="badge badge-muted mono">{{ resp.latency_ms | number: '1.2-2' }} ms</span>
                </div>
              </div>

              <div class="wire-dual">
                <div class="wire-col">
                  <div class="section-label">JSON-RPC Request</div>
                  <pre class="code-block">{{ formatJson(resp.jsonrpc_request) }}</pre>
                </div>
                <div class="wire-col">
                  <div class="section-label">JSON-RPC Response</div>
                  <pre class="code-block">{{ formatJson(resp.jsonrpc_response) }}</pre>
                </div>
              </div>
            </div>
          }
        </div>
      }
    </section>
  `,
  styles: `
    .catalog-layout {
      display: grid;
      grid-template-columns: minmax(0, 32%) minmax(0, 68%);
      gap: 0.85rem;
      align-items: start;
    }

    .tool-list {
      display: flex;
      flex-direction: column;
    }

    .tool-item {
      width: 100%;
      text-align: left;
      padding: 0.75rem 0.9rem;
      background: transparent;
      border: 0;
      border-bottom: 1px solid var(--border-subtle);
      border-left: 3px solid transparent;
      display: flex;
      flex-direction: column;
      gap: 0.25rem;
    }

    .tool-item:last-child {
      border-bottom: 0;
    }

    .tool-item:hover {
      background-color: rgba(27, 36, 52, 0.6);
    }

    .tool-item.selected {
      background-color: var(--bg-elevated);
      border-left-color: var(--primary);
    }

    .tool-item-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 0.45rem;
    }

    .tool-item-name {
      font-weight: 600;
      font-size: 0.82rem;
      color: var(--primary);
    }

    .tool-item-title {
      font-weight: 500;
      color: var(--text-primary);
      font-size: 0.84rem;
    }

    .tool-item-desc {
      font-size: 0.78rem;
      color: var(--text-muted);
    }

    .playground-pane {
      display: flex;
      flex-direction: column;
      gap: 0.85rem;
      min-width: 0;
    }

    .tool-subtitle {
      display: block;
      font-size: 0.78rem;
      color: var(--text-muted);
      margin-top: 0.15rem;
    }

    .playground-body {
      padding: 0.9rem;
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 0.9rem;
    }

    .schema-section,
    .editor-section {
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
      min-width: 0;
    }

    .section-label {
      font-family: var(--font-display);
      font-size: 0.78rem;
      font-weight: 600;
      color: var(--text-muted);
    }

    .schema-block {
      max-height: 280px;
    }

    .editor-top {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.4rem;
    }

    .editor-helpers {
      display: flex;
      gap: 0.4rem;
      flex-wrap: wrap;
    }

    .small-btn {
      min-height: 28px;
      padding: 0.2rem 0.55rem;
      font-size: 0.74rem;
    }

    .args-textarea {
      width: 100%;
      min-height: 170px;
      padding: 0.75rem;
      background-color: var(--bg-canvas);
      border: 1px solid var(--border-subtle);
      border-radius: var(--radius-sm);
      color: var(--text-primary);
      font-size: 0.79rem;
      line-height: 1.5;
      resize: vertical;
    }

    .args-textarea:focus {
      border-color: var(--primary);
    }

    .invoke-bar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.65rem;
      margin-top: 0.2rem;
    }

    .checkbox-label {
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
      font-size: 0.8rem;
      color: var(--text-muted);
      cursor: pointer;
    }

    .checkbox-label input {
      accent-color: var(--warning);
      width: 15px;
      height: 15px;
    }

    .wire-badges {
      display: flex;
      flex-wrap: wrap;
      gap: 0.35rem;
    }

    .wire-dual {
      padding: 0.9rem;
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 0.85rem;
    }

    .wire-col {
      display: flex;
      flex-direction: column;
      gap: 0.4rem;
      min-width: 0;
    }

    @media (max-width: 1023px) {
      .catalog-layout,
      .playground-body,
      .wire-dual {
        grid-template-columns: 1fr;
      }
    }
  `,
})
export class McpCatalogComponent {
  readonly tools = input.required<McpToolDefinition[]>();
  readonly calling = input<boolean>(false);
  readonly callError = input<string | null>(null);
  readonly lastResponse = input<McpCallResponse | null>(null);

  readonly invokeRequested = output<{
    name: string;
    arguments: Record<string, unknown>;
    simulateTransientFault: boolean;
  }>();

  readonly selectedToolName = signal<string>('query_service_catalog');
  readonly argsText = signal<string>('{\n  "service_name": "checkout-api"\n}');
  readonly simulateFault = signal<boolean>(false);
  readonly parseError = signal<string | null>(null);

  readonly selectedTool = computed<McpToolDefinition | null>(() => {
    const list = this.tools();
    if (!list.length) return null;
    return list.find((t) => t.name === this.selectedToolName()) ?? list[0];
  });

  constructor() {
    effect(() => {
      const current = this.selectedTool();
      if (current && !this.argsText().trim()) {
        this.resetSample(current);
      }
    });
  }

  selectTool(tool: McpToolDefinition): void {
    this.selectedToolName.set(tool.name);
    this.resetSample(tool);
  }

  resetSample(tool: McpToolDefinition): void {
    this.parseError.set(null);
    this.argsText.set(JSON.stringify(tool.sampleArguments ?? {}, null, 2));
  }

  loadInvalidSample(tool: McpToolDefinition): void {
    this.parseError.set(null);
    const invalidMap: Record<string, Record<string, unknown>> = {
      query_service_catalog: { tier: 'Tier-99', unknown_param: true },
      check_deployment_health: {},
      search_incident_playbooks: { query: '', top_k: 99 },
      validate_change_window: { tier: 'Tier-0', day_of_week: 'Tuesday', utc_hour: 29 },
    };
    this.argsText.set(JSON.stringify(invalidMap[tool.name] ?? { invalid: true }, null, 2));
  }

  onFaultToggle(event: Event): void {
    const target = event.target as HTMLInputElement;
    this.simulateFault.set(target.checked);
  }

  invokeTool(tool: McpToolDefinition): void {
    this.parseError.set(null);
    try {
      const parsed = JSON.parse(this.argsText() || '{}');
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
        this.parseError.set('Arguments must be a valid JSON object.');
        return;
      }
      this.invokeRequested.emit({
        name: tool.name,
        arguments: parsed as Record<string, unknown>,
        simulateTransientFault: this.simulateFault(),
      });
    } catch (err) {
      this.parseError.set(
        `Invalid JSON syntax: ${err instanceof Error ? err.message : 'parse failure'}`
      );
    }
  }

  formatJson(value: unknown): string {
    return JSON.stringify(value ?? {}, null, 2);
  }
}
