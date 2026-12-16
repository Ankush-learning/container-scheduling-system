import React, { useEffect, useState } from 'react';
import { CheckCircle2, Save } from 'lucide-react';
import { fetchConfig, updateConfig } from '../api/client';
import type { InterferenceSource, PlatformConfigSchema } from '../types/api';

export const ConfigPage: React.FC = () => {
  const [cfg, setCfg] = useState<PlatformConfigSchema | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchConfig()
      .then(setCfg)
      .catch((err) => setError(err?.message || 'Failed to load configuration'));
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cfg) return;
    setSaved(false);
    setError(null);
    try {
      const updated = await updateConfig(cfg);
      setCfg(updated);
      setSaved(true);
    } catch (err: any) {
      setError(err?.response?.data?.detail || err?.message || 'Failed to save configuration.');
    }
  };

  if (!cfg) {
    return <div className="text-sm text-slate-500">Loading configuration...</div>;
  }

  return (
    <form onSubmit={handleSave} className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Platform Configuration</h1>
          <p className="text-sm text-slate-500">
            Manage <code>config.yaml</code> defaults for optimization, simulation, and Kubernetes control.
          </p>
        </div>
        <button
          type="submit"
          disabled={cfg.read_only_mode}
          className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          <Save className="h-4 w-4" />
          Save Configuration
        </button>
      </div>

      {saved && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
          <CheckCircle2 className="h-4 w-4" />
          Configuration validated and saved to config.yaml.
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Shared & Live Kubernetes Engine Settings */}
        <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              ILP Solver & Live Kubernetes Capacity
            </h2>
            <p className="text-xs text-slate-500">
              Used by both Live Kubernetes controller and Simulation solver.
            </p>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">Default Node CPU (cores)</label>
              <input
                type="number"
                step="0.5"
                min="0.5"
                value={cfg.default_node_cpu}
                onChange={(e) => setCfg({ ...cfg, default_node_cpu: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Default Node Mem (MiB)</label>
              <input
                type="number"
                step="128"
                min="128"
                value={cfg.default_node_mem_mib}
                onChange={(e) => setCfg({ ...cfg, default_node_mem_mib: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
          </div>

          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">w1 (Nodes)</label>
              <input
                type="number"
                step="0.5"
                min="0"
                value={cfg.w1_nodes}
                onChange={(e) => setCfg({ ...cfg, w1_nodes: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">w2 (Interference)</label>
              <input
                type="number"
                step="0.5"
                min="0"
                value={cfg.w2_interference}
                onChange={(e) => setCfg({ ...cfg, w2_interference: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">w3 (Migration)</label>
              <input
                type="number"
                step="0.5"
                min="0"
                value={cfg.w3_migration}
                onChange={(e) => setCfg({ ...cfg, w3_migration: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
          </div>

          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">Headroom Ratio</label>
              <input
                type="number"
                step="0.05"
                min="0.1"
                max="1.0"
                value={cfg.headroom_ratio}
                onChange={(e) => setCfg({ ...cfg, headroom_ratio: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Time Limit (s)</label>
              <input
                type="number"
                min="1"
                max="300"
                value={cfg.time_limit_seconds}
                onChange={(e) => setCfg({ ...cfg, time_limit_seconds: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Fallback Threshold</label>
              <input
                type="number"
                min="1"
                max="500"
                value={cfg.max_ilp_containers}
                onChange={(e) => setCfg({ ...cfg, max_ilp_containers: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">Interference Source</label>
            <select
              value={cfg.interference_source}
              onChange={(e) =>
                setCfg({ ...cfg, interference_source: e.target.value as InterferenceSource })
              }
              className="mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm"
            >
              <option value="proxy">Proxy (Resource Pressure)</option>
              <option value="matrix">Measured Matrix (JSON)</option>
            </select>
          </div>
        </div>

        {/* Simulation & Control Loop Thresholds */}
        <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              Simulation Defaults & Anti-Thrashing Controls
            </h2>
            <p className="text-xs text-slate-500">
              Controls simulation loop defaults plus change threshold & hysteresis.
            </p>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">Change Threshold</label>
              <input
                type="number"
                step="0.01"
                min="0"
                max="1"
                value={cfg.change_threshold}
                onChange={(e) => setCfg({ ...cfg, change_threshold: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Hysteresis (steps)</label>
              <input
                type="number"
                min="0"
                max="100"
                value={cfg.hysteresis_steps}
                onChange={(e) => setCfg({ ...cfg, hysteresis_steps: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
          </div>

          <div className="grid grid-cols-3 gap-3 border-t border-slate-100 pt-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">Sim Containers</label>
              <input
                type="number"
                min="1"
                value={cfg.sim_num_containers}
                onChange={(e) => setCfg({ ...cfg, sim_num_containers: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Sim Steps</label>
              <input
                type="number"
                min="1"
                value={cfg.sim_num_steps}
                onChange={(e) => setCfg({ ...cfg, sim_num_steps: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Sim Seed</label>
              <input
                type="number"
                min="0"
                value={cfg.sim_seed}
                onChange={(e) => setCfg({ ...cfg, sim_seed: Number(e.target.value) })}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
          </div>
        </div>
      </div>
    </form>
  );
};
