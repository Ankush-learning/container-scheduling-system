import React, { useEffect, useState } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Activity, AlertTriangle, ArrowRightLeft, Cpu, HardDrive, Server } from 'lucide-react';
import {
  fetchAnalyticsComparison,
  fetchExperiments,
  fetchSchedulerHistory,
} from '../api/client';
import { StatCard } from '../components/StatCard';
import { useMode } from '../context/ModeContext';
import type { ExperimentMetadata, SchedulerHistoryItem } from '../types/api';

export const OverviewPage: React.FC = () => {
  const { mode, clusterHealth, clusterMetrics, latestPlacement } = useMode();
  const [experiments, setExperiments] = useState<ExperimentMetadata[]>([]);
  const [history, setHistory] = useState<SchedulerHistoryItem[]>([]);
  const [traceRows, setTraceRows] = useState<Record<string, unknown>[]>([]);

  useEffect(() => {
    const load = async () => {
      try {
        const [exps, hist, comp] = await Promise.all([
          fetchExperiments(),
          fetchSchedulerHistory(),
          fetchAnalyticsComparison({ source: mode }),
        ]);
        setExperiments(exps.slice(0, 5));
        setHistory(hist.slice(0, 6));
        const traces = comp.traces || {};
        const preferredKey =
          Object.keys(traces).find((k) => k.includes('ilp_full')) || Object.keys(traces)[0];
        setTraceRows(preferredKey ? traces[preferredKey].slice(0, 40) : []);
      } catch {
        // ignore transient errors
      }
    };
    load();
  }, [mode]);

  const currentOpt = latestPlacement[mode];
  const isK8s = mode === 'kubernetes';

  const workerNodes = clusterMetrics?.nodes.filter((n) => n.role === 'worker') || [];
  const activeWorkersCount = isK8s
    ? clusterHealth?.ready_node_count ?? 0
    : currentOpt?.nodes_used ?? 0;
  const containerCount = isK8s
    ? clusterMetrics?.total_pod_count ?? clusterHealth?.running_pod_count ?? 0
    : currentOpt
      ? Object.keys(currentOpt.proposed_placement).length
      : 0;

  const cpuUtil = isK8s
    ? `${clusterMetrics?.cpu_utilization_pct ?? 0}%`
    : currentOpt && currentOpt.after_utilization.length > 0
      ? `${(
          currentOpt.after_utilization.reduce((acc, n) => acc + n.cpu_pct, 0) /
          currentOpt.after_utilization.length
        ).toFixed(1)}%`
      : '—';

  const memUtil = isK8s
    ? `${clusterMetrics?.mem_utilization_pct ?? 0}%`
    : currentOpt && currentOpt.after_utilization.length > 0
      ? `${(
          currentOpt.after_utilization.reduce((acc, n) => acc + n.mem_pct, 0) /
          currentOpt.after_utilization.length
        ).toFixed(1)}%`
      : '—';

  const nodeAllocData = isK8s
    ? workerNodes.map((n) => ({
        node: n.name,
        cpuPct: n.cpu_utilization_pct ?? 0,
        memPct: n.mem_utilization_pct ?? 0,
      }))
    : (currentOpt?.after_utilization || []).map((n) => ({
        node: n.node,
        cpuPct: n.cpu_pct,
        memPct: n.mem_pct,
      }));

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Platform Overview</h1>
          <p className="text-sm text-slate-500">
            {isK8s
              ? 'Live Kubernetes cluster telemetry, pod placement, and metrics-server monitoring.'
              : 'Simulated dynamic container placement environment using PuLP CBC & heuristic baselines.'}
          </p>
        </div>
        <span
          className={`rounded-md border px-3 py-1 text-xs font-semibold ${
            isK8s
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
              : 'border-blue-200 bg-blue-50 text-blue-800'
          }`}
        >
          {isK8s ? 'MODE B: LIVE KUBERNETES DATA' : 'MODE A: SIMULATION DATA'}
        </span>
      </div>

      {isK8s && !clusterHealth?.connected && (
        <div className="flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div>
            <div className="font-medium">Kubernetes cluster not reachable</div>
            <div className="mt-0.5 text-xs text-amber-800">
              {clusterHealth?.error ||
                'Ensure kubeconfig is configured or a kind cluster is running (k8s/setup_cluster.ps1).'}
            </div>
          </div>
        </div>
      )}

      {/* KPI Grid */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label={isK8s ? 'Cluster Connection' : 'Operating Mode'}
          value={
            isK8s
              ? clusterHealth?.connected
                ? 'Connected'
                : 'Offline'
              : 'Simulation'
          }
          subvalue={
            isK8s
              ? `Namespace: ${clusterHealth?.namespace || 'placement-workloads'}`
              : 'PuLP CBC + Greedy Fallback'
          }
          badge={isK8s ? 'Live K8s' : 'Simulated'}
          badgeTone={isK8s ? (clusterHealth?.connected ? 'emerald' : 'rose') : 'blue'}
          icon={<Server className="h-4 w-4" />}
        />
        <StatCard
          label="Active Worker Nodes"
          value={activeWorkersCount}
          subvalue={
            isK8s
              ? `${clusterHealth?.worker_node_count ?? 0} total workers`
              : currentOpt
                ? `of ${currentOpt.total_nodes} simulated nodes`
                : 'Run Scheduler to populate'
          }
          icon={<Cpu className="h-4 w-4" />}
        />
        <StatCard
          label={isK8s ? 'Running Pods' : 'Simulated Containers'}
          value={containerCount}
          subvalue={
            isK8s && clusterMetrics
              ? `${clusterMetrics.measured_pod_count} measured, ${clusterMetrics.stale_or_fallback_count} fallback`
              : currentOpt
                ? `Method: ${currentOpt.method}`
                : 'No active placement yet'
          }
          icon={<Activity className="h-4 w-4" />}
        />
        <StatCard
          label="CPU / Memory Utilization"
          value={`${cpuUtil} / ${memUtil}`}
          subvalue={
            currentOpt
              ? `Interference: ${currentOpt.total_interference.toFixed(2)} | Migs: ${currentOpt.migration_count}`
              : 'Latest optimization pending'
          }
          badge={currentOpt?.status}
          badgeTone={currentOpt?.status === 'Optimal' ? 'emerald' : 'slate'}
          icon={<HardDrive className="h-4 w-4" />}
        />
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                {isK8s
                  ? 'Kubernetes Step Trajectory (Interference & Active Nodes)'
                  : 'Simulation Trajectory (ILP Full Step Metrics)'}
              </h2>
              <p className="text-xs text-slate-500">
                From actual {isK8s ? 'results/k8s' : 'results/sim'} StepMetric CSVs
              </p>
            </div>
          </div>
          <div className="h-60">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={traceRows}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="step" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Area
                  type="monotone"
                  dataKey="total_interference"
                  name="Interference"
                  stroke="#2563eb"
                  fill="#dbeafe"
                  strokeWidth={2}
                />
                <Area
                  type="monotone"
                  dataKey="nodes_used"
                  name="Nodes Used"
                  stroke="#059669"
                  fill="#d1fae5"
                  strokeWidth={2}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="mb-3">
            <h2 className="text-sm font-semibold text-slate-900">Node Allocation Summary (%)</h2>
            <p className="text-xs text-slate-500">
              {isK8s
                ? 'Live worker node CPU & memory utilization'
                : 'Latest simulated placement utilization per node'}
            </p>
          </div>
          <div className="h-60">
            {nodeAllocData.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={nodeAllocData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="node" tick={{ fontSize: 11 }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Bar dataKey="cpuPct" name="CPU %" fill="#2563eb" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="memPct" name="Memory %" fill="#64748b" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex h-full items-center justify-center text-xs text-slate-400">
                {isK8s
                  ? 'Connect a Kubernetes cluster to view live node allocation.'
                  : 'Run an optimization on the Scheduler page to view simulated node allocation.'}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Bottom Tables */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">Recent Optimization Runs</h2>
            <ArrowRightLeft className="h-4 w-4 text-slate-400" />
          </div>
          {history.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">
              No optimization runs in this session yet.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 font-medium">Mode</th>
                    <th className="py-2 font-medium">Method</th>
                    <th className="py-2 font-medium">Nodes</th>
                    <th className="py-2 font-medium">Interf</th>
                    <th className="py-2 font-medium">Migs</th>
                    <th className="py-2 font-medium">Time</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {history.map((item) => (
                    <tr key={item.run_id}>
                      <td className="py-2 capitalize">{item.mode}</td>
                      <td className="py-2 font-mono">{item.method}</td>
                      <td className="py-2 tabular-nums">{item.nodes_used}</td>
                      <td className="py-2 tabular-nums">{item.total_interference.toFixed(2)}</td>
                      <td className="py-2 tabular-nums">{item.migration_count}</td>
                      <td className="py-2 tabular-nums">{item.solve_time_sec.toFixed(3)}s</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-3 text-sm font-semibold text-slate-900">Recent UI Experiments</h2>
          {experiments.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">
              No UI-launched experiments yet. Visit Experiment Lab to run one.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 font-medium">Name</th>
                    <th className="py-2 font-medium">Kind</th>
                    <th className="py-2 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {experiments.map((exp) => (
                    <tr key={exp.experiment_id}>
                      <td className="py-2 font-medium text-slate-800">{exp.name}</td>
                      <td className="py-2 capitalize text-slate-600">{exp.kind}</td>
                      <td className="py-2">
                        <span className="rounded bg-slate-100 px-2 py-0.5 font-medium capitalize text-slate-700">
                          {exp.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
