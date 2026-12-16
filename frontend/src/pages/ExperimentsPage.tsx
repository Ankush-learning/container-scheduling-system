import React, { useEffect, useState } from 'react';
import {
  Line,
  LineChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  Legend,
} from 'recharts';
import { Play, Square, Terminal } from 'lucide-react';
import {
  cancelExperiment,
  fetchExperimentLogs,
  fetchExperimentResults,
  fetchExperiments,
  launchK8sResearchBenchmark,
  launchKubernetesExperiment,
  launchResearchBenchmark,
  launchSimulation,
} from '../api/client';
import { useMode } from '../context/ModeContext';
import type {
  ExperimentMetadata,
  ExperimentResultsResponse,
  InterferenceSource,
  MethodName,
} from '../types/api';

const ALL_METHODS: MethodName[] = [
  'first_fit',
  'best_fit',
  'ilp_no_interference',
  'ilp_no_migration',
  'ilp_full',
];

export const ExperimentsPage: React.FC = () => {
  const { mode, namespace } = useMode();
  const [experiments, setExperiments] = useState<ExperimentMetadata[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [logs, setLogs] = useState<{ stdout: string; stderr: string }>({ stdout: '', stderr: '' });
  const [results, setResults] = useState<ExperimentResultsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Simulation form state
  const [simName, setSimName] = useState('');
  const [containerCount, setContainerCount] = useState<number>(10);
  const [numSeeds, setNumSeeds] = useState<number>(2);
  const [numSteps, setNumSteps] = useState<number>(20);
  const [selectedMethods, setSelectedMethods] = useState<MethodName[]>(ALL_METHODS);
  const [w1, setW1] = useState<number>(10);
  const [w2, setW2] = useState<number>(2);
  const [w3, setW3] = useState<number>(5);
  const [headroom, setHeadroom] = useState<number>(0.8);
  const [hysteresis, setHysteresis] = useState<number>(5);
  const [changeThreshold, setChangeThreshold] = useState<number>(0.15);
  const [timeLimit, setTimeLimit] = useState<number>(2);
  const [interferenceSource, setInterferenceSource] = useState<InterferenceSource>('proxy');
  const [k8sApproved, setK8sApproved] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState<boolean>(false);

  const loadList = async () => {
    try {
      const list = await fetchExperiments();
      setExperiments(list);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadList();
    const timer = setInterval(loadList, 4000);
    return () => clearInterval(timer);
  }, []);

  // Load logs & results for selected experiment + WebSocket live streaming when running
  useEffect(() => {
    if (!selectedId) return;
    let active = true;
    const loadSelected = async () => {
      try {
        const l = await fetchExperimentLogs(selectedId);
        if (active) setLogs({ stdout: l.stdout, stderr: l.stderr });
        if (l.status === 'completed') {
          const r = await fetchExperimentResults(selectedId);
          if (active) setResults(r);
        } else {
          if (active) setResults(null);
        }
      } catch {
        // ignore
      }
    };
    loadSelected();

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${protocol}//${window.location.host}/ws/experiments/${selectedId}`);
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.stdout_chunk || msg.stderr_chunk) {
          setLogs((prev) => ({
            stdout: prev.stdout + (msg.stdout_chunk || ''),
            stderr: prev.stderr + (msg.stderr_chunk || ''),
          }));
        }
        if (msg.experiment?.status === 'completed') {
          loadList();
          fetchExperimentResults(selectedId).then((r) => active && setResults(r)).catch(() => {});
        }
      } catch {
        // ignore
      }
    };

    return () => {
      active = false;
      if (ws.readyState <= WebSocket.OPEN) ws.close();
    };
  }, [selectedId]);

  const toggleMethod = (m: MethodName) => {
    setSelectedMethods((prev) =>
      prev.includes(m) ? (prev.length > 1 ? prev.filter((x) => x !== m) : prev) : [...prev, m],
    );
  };

  const handleLaunchSim = async () => {
    setSubmitting(true);
    setError(null);
    try {
      const created = await launchSimulation({
        name: simName || undefined,
        scales: [containerCount],
        num_seeds: numSeeds,
        seed_start: 0,
        num_steps: numSteps,
        methods: selectedMethods,
        w1_nodes: w1,
        w2_interference: w2,
        w3_migration: w3,
        node_cpu: 4.0,
        node_mem_mib: 4096.0,
        headroom_ratio: headroom,
        hysteresis_steps: hysteresis,
        change_threshold: changeThreshold,
        time_limit_seconds: timeLimit,
        max_ilp_containers: 25,
        interference_source: interferenceSource,
        run_scalability_probe: false,
      });
      setSelectedId(created.experiment_id);
      await loadList();
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Failed to launch simulation.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleLaunchK8s = async () => {
    setSubmitting(true);
    setError(null);
    try {
      const created = await launchKubernetesExperiment({
        name: simName || undefined,
        methods: selectedMethods,
        seeds: [42],
        num_containers: containerCount,
        num_steps: numSteps,
        settle_seconds: 10,
        interference_source: interferenceSource,
        namespace,
        cleanup_after: true,
        approved: k8sApproved,
      });
      setSelectedId(created.experiment_id);
      setK8sApproved(false);
      await loadList();
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Failed to launch Kubernetes experiment.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleLaunchBenchmark = async () => {
    setSubmitting(true);
    setError(null);
    try {
      const created = await launchResearchBenchmark({
        name: simName || undefined,
        scales: [containerCount],
        num_seeds: numSeeds,
        seed_start: 0,
        num_steps: numSteps,
        time_limit_seconds: timeLimit,
      });
      setSelectedId(created.experiment_id);
      await loadList();
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Failed to launch 6-paper benchmark.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleLaunchK8sBenchmark = async () => {
    setSubmitting(true);
    setError(null);
    try {
      const created = await launchK8sResearchBenchmark({
        name: simName || undefined,
        seeds: [42],
        num_containers: containerCount,
        num_steps: numSteps,
        settle_seconds: 8,
        interference_source: interferenceSource,
        namespace,
        time_limit_seconds: timeLimit,
        cleanup_after: true,
        approved: k8sApproved,
      });
      setSelectedId(created.experiment_id);
      setK8sApproved(false);
      await loadList();
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Failed to launch Live K8s 6-paper benchmark.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = async (id: string) => {
    try {
      await cancelExperiment(id);
      await loadList();
    } catch {
      // ignore
    }
  };

  const firstTraceKey = results ? Object.keys(results.traces)[0] : undefined;
  const firstTraceData = firstTraceKey ? results?.traces[firstTraceKey] : [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Experiment Lab</h1>
        <p className="text-sm text-slate-500">
          Launch background simulation or live Kubernetes experiments, stream logs, and inspect CSV/JSON outputs.
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Experiment Config Form */}
        <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 lg:col-span-5">
          <h2 className="text-sm font-semibold text-slate-900">
            Configure {mode === 'kubernetes' ? 'Kubernetes' : 'Simulation'} Experiment
          </h2>

          <div>
            <label className="block text-xs font-medium text-slate-700">Experiment Name (optional)</label>
            <input
              type="text"
              value={simName}
              onChange={(e) => setSimName(e.target.value)}
              placeholder="e.g., Scale-10 Proxy Comparison"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
            />
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">Containers</label>
              <input
                type="number"
                min="2"
                max="200"
                value={containerCount}
                onChange={(e) => setContainerCount(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Seeds</label>
              <input
                type="number"
                min="1"
                max="50"
                value={numSeeds}
                onChange={(e) => setNumSeeds(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Steps</label>
              <input
                type="number"
                min="2"
                max="500"
                value={numSteps}
                onChange={(e) => setNumSteps(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">Algorithms</label>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {ALL_METHODS.map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => toggleMethod(m)}
                  className={`rounded border px-2 py-1 font-mono text-[11px] ${
                    selectedMethods.includes(m)
                      ? 'border-blue-600 bg-blue-50 text-blue-700'
                      : 'border-slate-200 bg-slate-50 text-slate-600'
                  }`}
                >
                  {m}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">w1</label>
              <input
                type="number"
                value={w1}
                onChange={(e) => setW1(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">w2</label>
              <input
                type="number"
                value={w2}
                onChange={(e) => setW2(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">w3</label>
              <input
                type="number"
                value={w3}
                onChange={(e) => setW3(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1 text-sm"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">Interference</label>
              <select
                value={interferenceSource}
                onChange={(e) => setInterferenceSource(e.target.value as InterferenceSource)}
                className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
              >
                <option value="proxy">Proxy</option>
                <option value="matrix">Measured Matrix</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Solver Limit (s)</label>
              <input
                type="number"
                min="1"
                max="60"
                value={timeLimit}
                onChange={(e) => setTimeLimit(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
              />
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">Headroom</label>
              <input
                type="number"
                step="0.05"
                value={headroom}
                onChange={(e) => setHeadroom(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Hysteresis</label>
              <input
                type="number"
                value={hysteresis}
                onChange={(e) => setHysteresis(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Threshold</label>
              <input
                type="number"
                step="0.05"
                value={changeThreshold}
                onChange={(e) => setChangeThreshold(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1 text-sm"
              />
            </div>
          </div>

          {mode === 'kubernetes' ? (
            <div className="space-y-2 border-t border-slate-100 pt-3">
              <label className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={k8sApproved}
                  onChange={(e) => setK8sApproved(e.target.checked)}
                />
                Approve deploying and migrating workloads in "{namespace}"
              </label>
              <button
                type="button"
                onClick={handleLaunchK8s}
                disabled={submitting || !k8sApproved}
                className="inline-flex w-full items-center justify-center gap-2 rounded-md bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                <Play className="h-4 w-4" />
                Run Kubernetes Experiment
              </button>
              <button
                type="button"
                onClick={handleLaunchK8sBenchmark}
                disabled={submitting || !k8sApproved}
                className="inline-flex w-full items-center justify-center gap-2 rounded-md border border-emerald-300 bg-emerald-50 px-4 py-2 text-sm font-medium text-emerald-900 hover:bg-emerald-100 disabled:opacity-50"
              >
                <Play className="h-4 w-4 text-emerald-700" />
                Run 6-Paper Live K8s Benchmark (Our ILP vs. 5 Papers)
              </button>
            </div>
          ) : (
            <div className="space-y-2">
              <button
                type="button"
                onClick={handleLaunchSim}
                disabled={submitting}
                className="inline-flex w-full items-center justify-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
              >
                <Play className="h-4 w-4" />
                Run Simulation
              </button>
              <button
                type="button"
                onClick={handleLaunchBenchmark}
                disabled={submitting}
                className="inline-flex w-full items-center justify-center gap-2 rounded-md border border-slate-300 bg-slate-50 px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-50"
              >
                <Play className="h-4 w-4 text-blue-600" />
                Run 6-Paper Research Benchmark (Our ILP vs. 5 Papers)
              </button>
            </div>
          )}
        </div>

        {/* History + Logs + Results */}
        <div className="space-y-4 lg:col-span-7">
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="mb-3 text-sm font-semibold text-slate-900">Experiment History</h2>
            {experiments.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-400">
                No experiments launched yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500">
                      <th className="py-2 font-medium">Experiment</th>
                      <th className="py-2 font-medium">Kind</th>
                      <th className="py-2 font-medium">Status</th>
                      <th className="py-2 font-medium">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {experiments.map((exp) => (
                      <tr
                        key={exp.experiment_id}
                        className={`cursor-pointer hover:bg-slate-50 ${
                          selectedId === exp.experiment_id ? 'bg-blue-50/50' : ''
                        }`}
                        onClick={() => setSelectedId(exp.experiment_id)}
                      >
                        <td className="py-2">
                          <div className="font-medium text-slate-900">{exp.name}</div>
                          <div className="font-mono text-[10px] text-slate-400">
                            {exp.experiment_id}
                          </div>
                        </td>
                        <td className="py-2 capitalize">{exp.kind}</td>
                        <td className="py-2">
                          <span
                            className={`rounded px-2 py-0.5 font-medium capitalize ${
                              exp.status === 'completed'
                                ? 'bg-emerald-100 text-emerald-800'
                                : exp.status === 'running'
                                  ? 'bg-blue-100 text-blue-800'
                                  : exp.status === 'failed'
                                    ? 'bg-rose-100 text-rose-800'
                                    : 'bg-slate-100 text-slate-700'
                            }`}
                          >
                            {exp.status}
                          </span>
                        </td>
                        <td className="py-2" onClick={(e) => e.stopPropagation()}>
                          {exp.status === 'running' && (
                            <button
                              type="button"
                              onClick={() => handleCancel(exp.experiment_id)}
                              className="inline-flex items-center gap-1 rounded border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 hover:bg-rose-100"
                            >
                              <Square className="h-3 w-3" />
                              Cancel
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {selectedId && (
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-900">
                <Terminal className="h-4 w-4 text-slate-500" />
                Execution Logs ({selectedId})
              </div>
              <pre className="max-h-56 overflow-auto rounded bg-slate-900 p-3 font-mono text-[11px] text-slate-100">
                {logs.stdout || 'Waiting for output...'}
                {logs.stderr ? `\n[STDERR]\n${logs.stderr}` : ''}
              </pre>
            </div>
          )}

          {results && results.summary.length > 0 && (
            <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-4">
              <h3 className="text-sm font-semibold text-slate-900">Experiment Results Summary</h3>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500">
                      <th className="py-2 font-medium">Method</th>
                      <th className="py-2 font-medium">Nodes</th>
                      <th className="py-2 font-medium">Interference</th>
                      <th className="py-2 font-medium">Migrations</th>
                      <th className="py-2 font-medium">Solve Time</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {results.summary.map((row, idx) => (
                      <tr key={idx}>
                        <td className="py-2 font-mono">{String(row.method)}</td>
                        <td className="py-2 tabular-nums">
                          {Number(row.mean_nodes_used_mean ?? 0).toFixed(2)}
                        </td>
                        <td className="py-2 tabular-nums">
                          {Number(row.mean_interference_mean ?? 0).toFixed(3)}
                        </td>
                        <td className="py-2 tabular-nums">
                          {Number(row.total_migrations_mean ?? 0).toFixed(1)}
                        </td>
                        <td className="py-2 tabular-nums">
                          {Number(row.mean_solve_time_sec_mean ?? row.mean_runtime_sec_mean ?? 0).toFixed(4)}s
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {firstTraceData && firstTraceData.length > 0 && (
                <div className="h-52">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={firstTraceData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="step" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Legend />
                      <Line
                        type="monotone"
                        dataKey="total_interference"
                        name="Interference"
                        stroke="#2563eb"
                        dot={false}
                      />
                      <Line
                        type="monotone"
                        dataKey="nodes_used"
                        name="Nodes Used"
                        stroke="#059669"
                        dot={false}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
