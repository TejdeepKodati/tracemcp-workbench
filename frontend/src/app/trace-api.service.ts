import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { Observable } from 'rxjs';
import {
  EvalReport,
  HealthResponse,
  McpCallResponse,
  McpToolsResponse,
  ScenarioItem,
  TraceRun,
} from './models';

@Injectable({ providedIn: 'root' })
export class TraceApiService {
  private readonly http = inject(HttpClient);

  getHealth(): Observable<HealthResponse> {
    return this.http.get<HealthResponse>('/api/health');
  }

  getMcpTools(): Observable<McpToolsResponse> {
    return this.http.get<McpToolsResponse>('/api/mcp/tools');
  }

  callMcpTool(payload: {
    name: string;
    arguments: Record<string, unknown>;
    simulate_transient_fault?: boolean;
    attempt?: number;
  }): Observable<McpCallResponse> {
    return this.http.post<McpCallResponse>('/api/mcp/call', payload);
  }

  getScenarios(): Observable<{ scenarios: ScenarioItem[] }> {
    return this.http.get<{ scenarios: ScenarioItem[] }>('/api/scenarios');
  }

  getTraces(): Observable<{ traces: TraceRun[]; count: number }> {
    return this.http.get<{ traces: TraceRun[]; count: number }>('/api/traces');
  }

  runAgent(payload: {
    task: string;
    simulate_fault: boolean;
    api_key?: string | null;
  }): Observable<TraceRun> {
    return this.http.post<TraceRun>('/api/agent/run', payload);
  }

  runEvals(): Observable<EvalReport> {
    return this.http.post<EvalReport>('/api/evals/run', {});
  }
}
