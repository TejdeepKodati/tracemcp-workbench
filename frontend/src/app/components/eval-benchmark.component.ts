import { CommonModule } from '@angular/common';
import { Component, input, output } from '@angular/core';
import { EvalReport } from '../models';

@Component({
  selector: 'app-eval-benchmark',
  standalone: true,
  imports: [CommonModule],
  template: `
    <section class="eval-page" aria-label="Automated Evaluation Benchmark">
      <div class="panel eval-header-card">
        <div class="eval-header-text">
          <h2 class="panel-title">Automated MCP Tool &amp; Schema Evaluation Suite</h2>
          <p class="eval-desc">
            Executes 6 deterministic benchmark assertions across tool selection precision, SQLite incident triage,
            change-window blocking during open SEV-1 incidents, transient fault recovery, and strict JSON Schema rejection.
          </p>
        </div>

        <button
          type="button"
          class="btn-primary"
          [disabled]="running()"
          (click)="runEvalsRequested.emit()"
        >
          @if (running()) {
            <span class="spinner" aria-hidden="true"></span>
            <span>Running Suite...</span>
          } @else {
            <span>{{ report() ? 'Re-run Eval Suite' : 'Run Eval Suite' }}</span>
          }
        </button>
      </div>

      @if (errorMessage()) {
        <div class="error-banner" role="alert">
          <span>{{ errorMessage() }}</span>
        </div>
      }

      @if (report(); as res) {
        <div class="metrics-strip">
          <div class="panel metric-cell">
            <span class="metric-label">Overall Pass Rate</span>
            <strong
              class="metric-value mono"
              [class.text-success]="res.pass_rate_pct === 100"
              [class.text-danger]="res.pass_rate_pct < 100"
            >
              {{ res.pass_rate_pct | number: '1.1-1' }}%
            </strong>
            <span class="metric-sub mono">{{ res.passed_cases }} / {{ res.total_cases }} cases passed</span>
          </div>

          <div class="panel metric-cell">
            <span class="metric-label">Tool Precision</span>
            <strong class="metric-value mono">{{ res.tool_precision_pct | number: '1.1-1' }}%</strong>
            <span class="metric-sub">Expected vs invoked tools</span>
          </div>

          <div class="panel metric-cell">
            <span class="metric-label">Schema Compliance</span>
            <strong class="metric-value mono text-success">{{ res.schema_validity_rate_pct | number: '1.1-1' }}%</strong>
            <span class="metric-sub">Valid &amp; rejected -32602 checks</span>
          </div>

          <div class="panel metric-cell">
            <span class="metric-label">Average Case Latency</span>
            <strong class="metric-value mono">{{ res.avg_latency_ms | number: '1.2-2' }} ms</strong>
            <span class="metric-sub mono">Executed {{ res.executed_at }}</span>
          </div>
        </div>

        <div class="panel">
          <div class="panel-header">
            <h3 class="panel-title">Case-by-Case Assertion Breakdown</h3>
            <span class="badge badge-success">{{ res.passed_cases }} PASS / {{ res.failed_cases }} FAIL</span>
          </div>

          <div class="table-scroll">
            <table class="eval-table">
              <thead>
                <tr>
                  <th>Case</th>
                  <th>Category</th>
                  <th>Tools Invoked</th>
                  <th>Status</th>
                  <th>Latency</th>
                  <th>Assertions</th>
                </tr>
              </thead>
              <tbody>
                @for (item of res.cases; track item.case_id) {
                  <tr>
                    <td data-label="Case">
                      <div class="case-name">{{ item.name }}</div>
                      <div class="mono case-id">{{ item.case_id }}</div>
                    </td>
                    <td data-label="Category">
                      <span class="badge badge-muted">{{ item.category }}</span>
                    </td>
                    <td data-label="Tools Invoked">
                      <div class="tool-chips">
                        @for (tool of item.actual_tools; track $index) {
                          <span class="badge badge-amber mono">{{ tool }}</span>
                        }
                      </div>
                    </td>
                    <td data-label="Status">
                      <span class="badge" [class]="item.passed ? 'badge-success' : 'badge-danger'">
                        {{ item.passed ? 'PASS' : 'FAIL' }}
                      </span>
                    </td>
                    <td data-label="Latency" class="mono latency-cell">{{ item.latency_ms | number: '1.2-2' }} ms</td>
                    <td data-label="Assertions">
                      <ul class="assertion-list">
                        @for (a of item.assertions; track a.label) {
                          <li>
                            <span class="assert-mark" [class.ok]="a.passed" [class.fail]="!a.passed">
                              {{ a.passed ? '[OK]' : '[FAIL]' }}
                            </span>
                            <span class="assert-label">{{ a.label }}</span>
                            <span class="assert-detail mono">&mdash; {{ a.detail }}</span>
                          </li>
                        }
                      </ul>
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        </div>
      } @else if (!running()) {
        <div class="panel empty-eval">
          <p>
            No benchmark run recorded in this session yet. Launch the suite to verify tool selection precision,
            SQLite telemetry grounding, fault-retry resilience, and JSON Schema enforcement.
          </p>
        </div>
      }
    </section>
  `,
  styles: `
    .eval-page {
      display: flex;
      flex-direction: column;
      gap: 0.85rem;
    }

    .eval-header-card {
      padding: 0.9rem 1rem;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.85rem;
    }

    .eval-header-text {
      max-width: 72ch;
    }

    .eval-desc {
      margin: 0.3rem 0 0;
      color: var(--text-muted);
      font-size: 0.83rem;
    }

    .metrics-strip {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 0.75rem;
    }

    .metric-cell {
      padding: 0.8rem 0.95rem;
      display: flex;
      flex-direction: column;
      gap: 0.25rem;
    }

    .metric-label {
      font-size: 0.76rem;
      color: var(--text-muted);
      font-weight: 500;
    }

    .metric-value {
      font-size: 1.45rem;
      font-weight: 600;
      line-height: 1.2;
      color: var(--text-primary);
    }

    .metric-sub {
      font-size: 0.73rem;
      color: var(--text-muted);
    }

    .text-success {
      color: var(--success-text);
    }

    .text-danger {
      color: var(--danger-text);
    }

    .table-scroll {
      overflow-x: auto;
    }

    .eval-table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.81rem;
    }

    .eval-table th,
    .eval-table td {
      padding: 0.7rem 0.85rem;
      text-align: left;
      vertical-align: top;
      border-bottom: 1px solid var(--border-subtle);
    }

    .eval-table th {
      background-color: rgba(27, 36, 52, 0.5);
      color: var(--text-muted);
      font-family: var(--font-display);
      font-size: 0.77rem;
      font-weight: 600;
      white-space: nowrap;
    }

    .eval-table tbody tr:last-child td {
      border-bottom: 0;
    }

    .case-name {
      font-weight: 600;
      color: var(--text-primary);
    }

    .case-id {
      font-size: 0.72rem;
      color: var(--text-muted);
      margin-top: 0.18rem;
    }

    .tool-chips {
      display: flex;
      flex-wrap: wrap;
      gap: 0.3rem;
    }

    .latency-cell {
      white-space: nowrap;
      color: var(--text-primary);
    }

    .assertion-list {
      margin: 0;
      padding: 0;
      list-style: none;
      display: flex;
      flex-direction: column;
      gap: 0.25rem;
    }

    .assert-mark {
      font-family: var(--font-mono);
      font-size: 0.72rem;
      font-weight: 600;
      margin-right: 0.35rem;
    }

    .assert-mark.ok {
      color: var(--success-text);
    }

    .assert-mark.fail {
      color: var(--danger-text);
    }

    .assert-label {
      color: var(--text-primary);
    }

    .assert-detail {
      color: var(--text-muted);
      font-size: 0.73rem;
    }

    .empty-eval {
      padding: 1.5rem;
      color: var(--text-muted);
    }

    .empty-eval p {
      margin: 0;
    }

    @media (max-width: 900px) {
      .metrics-strip {
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }
    }

    @media (max-width: 760px) {
      .table-scroll {
        overflow-x: visible;
      }

      .eval-table,
      .eval-table tbody,
      .eval-table tr,
      .eval-table td {
        display: block;
        width: 100%;
      }

      .eval-table thead {
        position: absolute;
        width: 1px;
        height: 1px;
        overflow: hidden;
        clip: rect(0, 0, 0, 0);
      }

      .eval-table tr {
        padding: 0.85rem;
        border-bottom: 1px solid var(--border-subtle);
        display: flex;
        flex-direction: column;
        gap: 0.6rem;
      }

      .eval-table tbody tr:last-child {
        border-bottom: 0;
      }

      .eval-table td {
        padding: 0;
        border-bottom: 0;
        display: flex;
        flex-direction: column;
        gap: 0.22rem;
        min-width: 0;
      }

      .eval-table td::before {
        content: attr(data-label);
        font-family: var(--font-display);
        font-size: 0.7rem;
        font-weight: 600;
        color: var(--text-muted);
      }

      .case-id,
      .assert-detail {
        overflow-wrap: anywhere;
        word-break: break-word;
      }

      .tool-chips .badge {
        white-space: normal;
        word-break: break-word;
      }
    }

    @media (max-width: 520px) {
      .metrics-strip {
        grid-template-columns: 1fr;
      }
    }
  `,
})
export class EvalBenchmarkComponent {
  readonly report = input<EvalReport | null>(null);
  readonly running = input<boolean>(false);
  readonly errorMessage = input<string | null>(null);

  readonly runEvalsRequested = output<void>();
}
