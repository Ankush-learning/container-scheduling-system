import React, { useEffect, useMemo, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  fetchAnalyticsComparison,
  fetchAnalyticsInterference,
  fetchAnalyticsScalability,
  fetchAnalyticsSummary,
  fetchResearchBenchmark,
} from '../api/client';

export const AnalyticsPage: React.FC = () => {
  const [source, setSource] = useState<'simulation' | 'kubernetes' | 'research_benchmark'>('simulation');
  const [experimentId, setExperimentId] = useState<string>('');
  const [scaleFilter, setScaleFilter] = useState<string>('all');
  const [methodFilter, setMethodFilter] = useState<string>('all');

  const [availableExps, setAvailableExps] = useState<any[]>([]);
  const [summaryRows, setSummaryRows] = useState<any[]>([]);
  const [statRows, setStatRows] = useState<any[]>([]);
  const [traces, setTraces] = useState<Record<string, any[]>>({});
  const [scalabilityRows, setScalabilityRows] = useState<any[]>([]);
  const [interferencePairs, setInterferencePairs] = useState<any[]>([]);

  useEffect(() => {
    fetchAnalyticsSummary()
      .then((d) => setAvailableExps(d.available_experiments || []))
      .catch(() => {});
    fetchAnalyticsInterference()
      .then((d) => {
        const pairs = d.measured_matrix?.pairs || {};
        setInterferencePairs(
          Object.entries(pairs).map(([pair, penalty]) => ({ pair, penalty: Number(penalty) })),
        );
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const load = async () => {
      try {
        if (source === 'research_benchmark') {
          const bench = await fetchResearchBenchmark();
          setSummaryRows(bench.summary || []);
          setStatRows(bench.statistical_tests || []);
          setTraces({});
          setScalabilityRows([]);
          return;
        }
        setStatRows([]);
        const [comp, scal] = await Promise.all([
          fetchAnalyticsComparison({
            source,
            experiment_id: experimentId || undefined,
          }),
          fetchAnalyticsScalability(experimentId || undefined),
        ]);
        setSummaryRows(comp.summary || []);
        setTraces(comp.traces || {});
        setScalabilityRows(scal.ilp_scalability || []);
      } catch {
        // ignore
      }
    };
    load();
  }, [source, experimentId]);

  const scales = useMemo(() => {
    const s = new Set<number>();
    summaryRows.forEach((r) => {
      if (r.scale != null) s.add(Number(r.scale));
    });
    return Array.from(s).sort((a, b) => a - b);
  }, [summaryRows]);

  const methods = useMemo(() => {
    const m = new Set<string>();
    summaryRows.forEach((r) => {
      if (r.method) m.add(String(r.method));
    });
    return Array.from(m);
  }, [summaryRows]);

  const filteredSummary = useMemo(() => {
    return summaryRows.filter((r) => {
      if (scaleFilter !== 'all' && Number(r.scale) !== Number(scaleFilter)) return false;
      if (methodFilter !== 'all' && String(r.method) !== methodFilter) return false;
      return true;
    });
  }, [summaryRows, scaleFilter, methodFilter]);

  const scalabilityChartData = useMemo(() => {
    const grouped: Record<number, { scale: number; initTime: number; reoptTime: number }> = {};
    scalabilityRows.forEach((r) => {
      const sc = Number(r.scale);
      if (!grouped[sc]) grouped[sc] = { scale: sc, initTime: 0, reoptTime: 0 };
      if (r.solve_type === 'init') grouped[sc].initTime += Number(r.solve_time_sec || 0);
      if (r.solve_type === 'reopt') grouped[sc].reoptTime += Number(r.solve_time_sec || 0);
    });
    const counts: Record<number, { init: number; reopt: number }> = {};
    scalabilityRows.forEach((r) => {
      const sc = Number(r.scale);
      if (!counts[sc]) counts[sc] = { init: 0, reopt: 0 };
      if (r.solve_type === 'init') counts[sc].init += 1;
      if (r.solve_type === 'reopt') counts[sc].reopt += 1;
    });
    return Object.values(grouped)
      .map((item) => ({
        scale: item.scale,
        initTime: Number((item.initTime / Math.max(1, counts[item.scale]?.init || 1)).toFixed(3)),
        reoptTime: Number((item.reoptTime / Math.max(1, counts[item.scale]?.reopt || 1)).toFixed(3)),
      }))
      .sort((a, b) => a.scale - b.scale);
  }, [scalabilityRows]);

  const firstTraceKey =
    Object.keys(traces).find((k) => k.includes('ilp_full')) || Object.keys(traces)[0];
  const traceData = firstTraceKey ? traces[firstTraceKey] : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Research Analytics</h1>
          <p className="text-sm text-slate-500">
            Visualizations generated directly from actual CSV and JSON experiment outputs.
          </p>
        </div>

        {/* Filters */}
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={source}
            onChange={(e) => {
              setSource(e.target.value as 'simulation' | 'kubernetes' | 'research_benchmark');
              setExperimentId('');
              setScaleFilter('all');
            }}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="simulation">Simulation Results</option>
            <option value="kubernetes">Kubernetes Results</option>
            <option value="research_benchmark">Published Papers Benchmark (6-Paper, 20-Seed)</option>
          </select>

          <select
            value={experimentId}
            onChange={(e) => setExperimentId(e.target.value)}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="">Baseline Research Dataset</option>
            {availableExps.map((e) => (
              <option key={e.experiment_id} value={e.experiment_id}>
                {e.name} ({e.kind})
              </option>
            ))}
          </select>

          {scales.length > 0 && (
            <select
              value={scaleFilter}
              onChange={(e) => setScaleFilter(e.target.value)}
              className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="all">All Scales</option>
              {scales.map((s) => (
                <option key={s} value={s}>
                  {s} containers
                </option>
              ))}
            </select>
          )}

          <select
            value={methodFilter}
            onChange={(e) => setMethodFilter(e.target.value)}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="all">All Algorithms</option>
            {methods.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Charts Grid */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">1. Active Nodes by Algorithm</h2>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={filteredSummary}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="method" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="mean_nodes_used_mean" name="Mean Nodes Used" fill="#2563eb" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">
            2. Pairwise Interference Comparison
          </h2>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={filteredSummary}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="method" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="mean_interference_mean" name="Mean Interference" fill="#0ea5e9" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">
            3. Total Migrations & Migration Cost
          </h2>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={filteredSummary}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="method" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="total_migrations_mean" name="Migrations" fill="#f59e0b" />
                <Bar dataKey="total_migration_cost_mean" name="Migration Cost" fill="#64748b" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">
            {source === 'research_benchmark'
              ? '4. Scheduling Runtime & Capacity Violations'
              : '4. Solver Execution Time & Greedy Fallback Rate'}
          </h2>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={filteredSummary}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="method" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Bar
                  dataKey={source === 'research_benchmark' ? 'mean_runtime_sec_mean' : 'mean_solve_time_sec_mean'}
                  name="Mean Solve Time (s)"
                  fill="#059669"
                />
                <Bar
                  dataKey={source === 'research_benchmark' ? 'capacity_violations_mean' : 'fallback_rate_mean'}
                  name={source === 'research_benchmark' ? 'Capacity Violations' : 'Fallback Rate'}
                  fill="#ef4444"
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">
            {source === 'research_benchmark'
              ? '5. Common Objective Score (J = 10N + 2I + 5M)'
              : '5. Raw ILP Scalability vs Container Count'}
          </h2>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              {source === 'research_benchmark' ? (
                <BarChart data={filteredSummary}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="method" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Bar dataKey="common_objective_j_mean" name="Common Objective J" fill="#2563eb" />
                </BarChart>
              ) : (
                <LineChart data={scalabilityChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="scale" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend />
                  <Line type="monotone" dataKey="initTime" name="Cold Init (s)" stroke="#2563eb" />
                  <Line type="monotone" dataKey="reoptTime" name="Warm Reopt (s)" stroke="#059669" />
                </LineChart>
              )}
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">
            {source === 'research_benchmark'
              ? '6. CPU & Memory Load Imbalance (Std Dev)'
              : `6. Step-by-Step Trajectory (${firstTraceKey || 'none'})`}
          </h2>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              {source === 'research_benchmark' ? (
                <BarChart data={filteredSummary}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="method" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="mean_cpu_imbalance_mean" name="CPU Imbalance" fill="#7c3aed" />
                  <Bar dataKey="mean_mem_imbalance_mean" name="Mem Imbalance" fill="#0891b2" />
                </BarChart>
              ) : (
                <LineChart data={traceData}>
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
                    dataKey="migration_count"
                    name="Migrations"
                    stroke="#f59e0b"
                    dot={false}
                  />
                </LineChart>
              )}
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Statistical Significance Table (when viewing Published Papers Benchmark) */}
      {source === 'research_benchmark' && statRows.length > 0 && (
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">
            Paired Statistical Tests: Our Full ILP vs. Published Papers (Wilcoxon Signed-Rank, 20 Seeds)
          </h2>
          <div className="max-h-80 overflow-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-white">
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 font-medium">Scale</th>
                  <th className="py-2 font-medium">Competitor</th>
                  <th className="py-2 font-medium">Metric</th>
                  <th className="py-2 font-medium">Our Mean</th>
                  <th className="py-2 font-medium">Comp Mean</th>
                  <th className="py-2 font-medium">Improv %</th>
                  <th className="py-2 font-medium">Wilcoxon p</th>
                  <th className="py-2 font-medium">Sig (p&lt;0.05)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {statRows
                  .filter((r) => scaleFilter === 'all' || Number(r.scale) === Number(scaleFilter))
                  .map((r, idx) => (
                    <tr key={idx}>
                      <td className="py-1.5 tabular-nums">{r.scale}</td>
                      <td className="py-1.5 font-mono">{r.competitor}</td>
                      <td className="py-1.5 font-mono">{r.metric}</td>
                      <td className="py-1.5 tabular-nums">{Number(r.our_mean).toFixed(3)}</td>
                      <td className="py-1.5 tabular-nums">{Number(r.competitor_mean).toFixed(3)}</td>
                      <td className="py-1.5 tabular-nums">{Number(r.improvement_pct_lower_better).toFixed(1)}%</td>
                      <td className="py-1.5 font-mono">{Number(r.wilcoxon_p_value).toExponential(2)}</td>
                      <td className="py-1.5">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                            r.significant_p05
                              ? 'bg-emerald-100 text-emerald-800'
                              : 'bg-slate-100 text-slate-600'
                          }`}
                        >
                          {String(r.significant_p05)}
                        </span>
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Measured Interference Matrix */}
      {interferencePairs.length > 0 && (
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">
            Measured Pairwise Interference Matrix (Docker + stress-ng)
          </h2>
          <div className="h-52">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={interferencePairs}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="pair" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="penalty" name="Measured Penalty" fill="#334155" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </div>
  );
};
