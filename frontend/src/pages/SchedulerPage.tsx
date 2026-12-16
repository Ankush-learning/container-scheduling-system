import React, { useState } from 'react';
import { AlertCircle, CheckCircle2, Play, ShieldAlert } from 'lucide-react';
import { applyPlacement, previewPlacement } from '../api/client';
import { useMode } from '../context/ModeContext';
import type {
  ApplyPlacementResponse,
  InterferenceSource,
  MethodName,
  OptimizeResponse,
} from '../types/api';

const METHODS: { value: MethodName; label: string }[] = [
  { value: 'ilp_full', label: 'Full ILP (Consolidation + Interference + Migration)' },
  { value: 'ilp_no_interference', label: 'ILP without Interference (w2 = 0)' },
  { value: 'ilp_no_migration', label: 'ILP without Migration (w3 = 0)' },
  { value: 'best_fit', label: 'Best Fit Heuristic' },
  { value: 'first_fit', label: 'First Fit Heuristic' },
  { value: 'rocams_2024', label: 'Paper: ROCAMS (Rabieyan et al., 2024 — Energy/Balance MILP)' },
  { value: 'li_2024', label: 'Paper: Li et al. (2024 — ML Interference Predictor)' },
  { value: 'two_stage_2022', label: 'Paper: Two-Stage (Zhang et al., 2022 — BACP + ATCM)' },
  { value: 'yan_2022', label: 'Paper: Yan et al. (2022 — Chance-Constrained UCaC)' },
  { value: 'tetris_2024', label: 'Paper: Tetris (Xu et al., 2024 — Predictive MPC)' },
];

export const SchedulerPage: React.FC = () => {
  const { mode, namespace, clusterHealth, latestPlacement, setLatestPlacementForMode, refreshCluster } =
    useMode();

  const [method, setMethod] = useState<MethodName>('ilp_full');
  const [interferenceSource, setInterferenceSource] = useState<InterferenceSource>('proxy');
  const [w1, setW1] = useState<number>(10);
  const [w2, setW2] = useState<number>(2);
  const [w3, setW3] = useState<number>(5);
  const [headroom, setHeadroom] = useState<number>(0.8);
  const [timeLimit, setTimeLimit] = useState<number>(10);
  const [numContainers, setNumContainers] = useState<number>(10);
  const [seed, setSeed] = useState<number>(42);

  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [approved, setApproved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [applyResult, setApplyResult] = useState<ApplyPlacementResponse | null>(null);

  const result: OptimizeResponse | null = latestPlacement[mode];

  const handleRun = async () => {
    setLoading(true);
    setError(null);
    setApplyResult(null);
    setApproved(false);
    try {
      const res = await previewPlacement({
        mode,
        method,
        interference_source: interferenceSource,
        w1_nodes: w1,
        w2_interference: w2,
        w3_migration: w3,
        headroom_ratio: headroom,
        time_limit_seconds: timeLimit,
        num_containers: numContainers,
        seed,
        namespace,
      });
      setLatestPlacementForMode(mode, res);
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Optimization failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleApply = async () => {
    if (!result || !approved) return;
    setApplying(true);
    setError(null);
    try {
      const res = await applyPlacement({
        proposed_placement: result.proposed_placement,
        approved: true,
        namespace,
        wait_for_rollout: true,
      });
      setApplyResult(res);
      setApproved(false);
      await refreshCluster();
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Migration apply failed.');
    } finally {
      setApplying(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Placement Scheduler</h1>
        <p className="text-sm text-slate-500">
          Configure objective weights, algorithm, and solver constraints. Mode:{' '}
          <span className="font-semibold text-slate-800">
            {mode === 'kubernetes' ? 'Live Kubernetes' : 'Simulation'}
          </span>
          .
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Controls */}
        <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 lg:col-span-4">
          <h2 className="text-sm font-semibold text-slate-900">Optimization Parameters</h2>

          <div>
            <label className="block text-xs font-medium text-slate-700">Scheduling Algorithm</label>
            <select
              value={method}
              onChange={(e) => setMethod(e.target.value as MethodName)}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
            >
              {METHODS.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">Interference Source</label>
            <select
              value={interferenceSource}
              onChange={(e) => setInterferenceSource(e.target.value as InterferenceSource)}
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
            >
              <option value="proxy">Proxy (Resource Pressure Contention)</option>
              <option value="matrix">Measured Matrix (data/measured_interference.json)</option>
            </select>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">w1 (Nodes)</label>
              <input
                type="number"
                step="0.5"
                value={w1}
                onChange={(e) => setW1(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">w2 (Interf)</label>
              <input
                type="number"
                step="0.5"
                value={w2}
                onChange={(e) => setW2(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">w3 (Mig)</label>
              <input
                type="number"
                step="0.5"
                value={w3}
                onChange={(e) => setW3(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">Headroom Ratio</label>
              <input
                type="number"
                step="0.05"
                min="0.1"
                max="1.0"
                value={headroom}
                onChange={(e) => setHeadroom(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Time Limit (s)</label>
              <input
                type="number"
                min="1"
                max="120"
                value={timeLimit}
                onChange={(e) => setTimeLimit(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
              />
            </div>
          </div>

          {mode === 'simulation' && (
            <div className="grid grid-cols-2 gap-3 border-t border-slate-100 pt-3">
              <div>
                <label className="block text-xs font-medium text-slate-700">Containers</label>
                <input
                  type="number"
                  min="2"
                  max="100"
                  value={numContainers}
                  onChange={(e) => setNumContainers(Number(e.target.value))}
                  className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700">Seed</label>
                <input
                  type="number"
                  min="0"
                  value={seed}
                  onChange={(e) => setSeed(Number(e.target.value))}
                  className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                />
              </div>
            </div>
          )}

          <button
            type="button"
            onClick={handleRun}
            disabled={loading}
            className="inline-flex w-full items-center justify-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            {loading
              ? 'Solving...'
              : mode === 'kubernetes'
                ? 'Preview Cluster Placement'
                : 'Run Placement Solver'}
          </button>
        </div>

        {/* Results & Approval */}
        <div className="space-y-4 lg:col-span-8">
          {error && (
            <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {applyResult && (
            <div className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
              <div>
                <div className="font-semibold">
                  Placement applied ({applyResult.migrated_workloads.length} workload(s) migrated,
                  rollout ready: {String(applyResult.rollout_ready)})
                </div>
                <div className="text-xs text-emerald-800">{applyResult.note}</div>
              </div>
            </div>
          )}

          {!result ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-dashed border-slate-300 bg-white text-sm text-slate-400">
              Run the placement solver to inspect objective breakdown and proposed migrations.
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] uppercase text-slate-500">Status</div>
                  <div className="mt-1 text-sm font-semibold text-slate-900">{result.status}</div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] uppercase text-slate-500">Objective</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">
                    {result.objective_breakdown.total_objective.toFixed(2)}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] uppercase text-slate-500">Nodes Used</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">
                    {result.nodes_used} / {result.total_nodes}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] uppercase text-slate-500">Interference</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">
                    {result.total_interference.toFixed(3)}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] uppercase text-slate-500">Migrations</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">
                    {result.migration_count} ({result.migration_cost.toFixed(2)})
                  </div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] uppercase text-slate-500">Solve Time</div>
                  <div className="mt-1 text-sm font-semibold tabular-nums text-slate-900">
                    {result.solve_time_sec.toFixed(4)}s
                  </div>
                </div>
              </div>

              {/* Migration Diff */}
              <div className="rounded-lg border border-slate-200 bg-white p-4">
                <h3 className="mb-2 text-sm font-semibold text-slate-900">
                  Proposed Migrations ({result.migrations.length})
                </h3>
                {result.migrations.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    No container migrations required; current placement is retained.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-slate-200 text-slate-500">
                          <th className="py-2 font-medium">Container</th>
                          <th className="py-2 font-medium">From Node</th>
                          <th className="py-2 font-medium">To Node</th>
                          <th className="py-2 font-medium">CPU</th>
                          <th className="py-2 font-medium">Memory</th>
                          <th className="py-2 font-medium">Mig Cost</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {result.migrations.map((m) => (
                          <tr key={m.container}>
                            <td className="py-2 font-mono font-semibold">{m.container}</td>
                            <td className="py-2 font-mono text-slate-600">{m.from_node || '—'}</td>
                            <td className="py-2 font-mono text-blue-700">{m.to_node}</td>
                            <td className="py-2 tabular-nums">{m.cpu.toFixed(3)}</td>
                            <td className="py-2 tabular-nums">{m.mem_mib.toFixed(1)} MiB</td>
                            <td className="py-2 tabular-nums">{m.migration_cost.toFixed(3)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Explicit Approval Panel for Live K8s */}
              {mode === 'kubernetes' && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">
                  <div className="flex items-start gap-2.5">
                    <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
                    <div className="flex-1 text-xs text-amber-900">
                      <div className="font-semibold">
                        Explicit Approval Required for Live Kubernetes Migration
                      </div>
                      <p className="mt-1">{result.migration_note}</p>
                      <label className="mt-3 flex items-center gap-2 font-medium">
                        <input
                          type="checkbox"
                          checked={approved}
                          onChange={(e) => setApproved(e.target.checked)}
                          disabled={Boolean(clusterHealth?.read_only_mode)}
                          className="h-4 w-4 rounded border-slate-300"
                        />
                        I approve patching Deployment nodeSelectors in namespace "{namespace}".
                      </label>
                      <div className="mt-3">
                        <button
                          type="button"
                          onClick={handleApply}
                          disabled={!approved || applying || Boolean(clusterHealth?.read_only_mode)}
                          className="rounded-md bg-slate-900 px-4 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-40"
                        >
                          {applying ? 'Applying & Waiting for Rollout...' : 'Apply Approved Placement'}
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};
