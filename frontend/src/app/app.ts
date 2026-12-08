import { CommonModule } from '@angular/common';
import { Component, inject, OnInit, signal } from '@angular/core';
import { EvalBenchmarkComponent } from './components/eval-benchmark.component';
import { McpCatalogComponent } from './components/mcp-catalog.component';
import { TraceWorkbenchComponent } from './components/trace-workbench.component';
import {
  ActiveView,
  EvalReport,
  HealthResponse,
  McpCallResponse,
  McpToolDefinition,
  ScenarioItem,
  TraceRun,
} from './models';
import { TraceApiService } from './trace-api.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [
    CommonModule,
    TraceWorkbenchComponent,
    McpCatalogComponent,
    EvalBenchmarkComponent,
  ],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App implements OnInit {
  private readonly api = inject(TraceApiService);

  readonly activeView = signal<ActiveView>('trace');
  readonly health = signal<HealthResponse | null>(null);
  readonly healthStatus = signal<'checking' | 'online' | 'offline'>('checking');

  readonly tools = signal<McpToolDefinition[]>([]);
  readonly scenarios = signal<ScenarioItem[]>([]);
  readonly traces = signal<TraceRun[]>([]);
  readonly selectedRunId = signal<string | null>(null);

  readonly loadingTraces = signal<boolean>(true);
  readonly runningAgent = signal<boolean>(false);
  readonly traceError = signal<string | null>(null);

  readonly callingTool = signal<boolean>(false);
  readonly toolCallError = signal<string | null>(null);
  readonly lastToolResponse = signal<McpCallResponse | null>(null);

  readonly runningEvals = signal<boolean>(false);
  readonly evalError = signal<string | null>(null);
  readonly evalReport = signal<EvalReport | null>(null);

  ngOnInit(): void {
    this.bootstrapConsole();
  }

  bootstrapConsole(): void {
    this.api.getHealth().subscribe({
      next: (res) => {
        this.health.set(res);
        this.healthStatus.set('online');
      },
      error: () => {
        this.healthStatus.set('offline');
      },
    });

    this.api.getMcpTools().subscribe({
      next: (res) => this.tools.set(res.tools),
      error: () => this.traceError.set('Unable to load MCP tool catalog from /api/mcp/tools.'),
    });

    this.api.getScenarios().subscribe({
      next: (res) => this.scenarios.set(res.scenarios),
      error: () => undefined,
    });

    this.loadingTraces.set(true);
    this.api.getTraces().subscribe({
      next: (res) => {
        this.traces.set(res.traces);
        if (res.traces.length && !this.selectedRunId()) {
          this.selectedRunId.set(res.traces[0].run_id);
        }
        this.loadingTraces.set(false);
      },
      error: () => {
        this.loadingTraces.set(false);
        this.traceError.set('Failed to fetch trace history from /api/traces.');
      },
    });
  }

  handleRunAgent(payload: {
    task: string;
    simulateFault: boolean;
    apiKey: string | null;
  }): void {
    this.runningAgent.set(true);
    this.traceError.set(null);

    this.api
      .runAgent({
        task: payload.task,
        simulate_fault: payload.simulateFault,
        api_key: payload.apiKey,
      })
      .subscribe({
        next: (traceRun) => {
          this.traces.update((current) => [traceRun, ...current].slice(0, 25));
          this.selectedRunId.set(traceRun.run_id);
          this.runningAgent.set(false);
        },
        error: (err) => {
          this.runningAgent.set(false);
          this.traceError.set(
            err?.error?.detail || 'Agent execution failed. Verify FastAPI backend is reachable.'
          );
        },
      });
  }

  handleInvokeMcpTool(payload: {
    name: string;
    arguments: Record<string, unknown>;
    simulateTransientFault: boolean;
  }): void {
    this.callingTool.set(true);
    this.toolCallError.set(null);

    this.api
      .callMcpTool({
        name: payload.name,
        arguments: payload.arguments,
        simulate_transient_fault: payload.simulateTransientFault,
        attempt: 1,
      })
      .subscribe({
        next: (resp) => {
          this.lastToolResponse.set(resp);
          this.callingTool.set(false);
        },
        error: () => {
          this.callingTool.set(false);
          this.toolCallError.set('Failed to invoke /api/mcp/call.');
        },
      });
  }

  handleRunEvals(): void {
    this.runningEvals.set(true);
    this.evalError.set(null);

    this.api.runEvals().subscribe({
      next: (report) => {
        this.evalReport.set(report);
        this.runningEvals.set(false);
      },
      error: () => {
        this.runningEvals.set(false);
        this.evalError.set('Evaluation benchmark execution failed.');
      },
    });
  }
}
