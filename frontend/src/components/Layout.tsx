import React from 'react';
import { NavLink } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Cpu,
  FlaskConical,
  LayoutDashboard,
  Network,
  RefreshCw,
  Server,
  Settings,
  Sliders,
} from 'lucide-react';
import { useMode } from '../context/ModeContext';

const navItems = [
  { to: '/', label: 'Overview', icon: LayoutDashboard },
  { to: '/visualizer', label: 'Cluster Visualizer', icon: Network },
  { to: '/scheduler', label: 'Scheduler', icon: Sliders },
  { to: '/experiments', label: 'Experiment Lab', icon: FlaskConical },
  { to: '/analytics', label: 'Analytics', icon: BarChart3 },
  { to: '/config', label: 'Configuration', icon: Settings },
];

export const Layout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { mode, setMode, clusterHealth, namespace, refreshCluster } = useMode();

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      {/* Persistent Sidebar */}
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-white md:flex">
        <div className="flex h-14 items-center gap-2.5 border-b border-slate-200 px-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-blue-600 text-white">
            <Cpu className="h-4 w-4" />
          </div>
          <div className="leading-tight">
            <div className="text-sm font-semibold text-slate-900">ILP Scheduler</div>
            <div className="text-[11px] text-slate-500">Container Placement</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  `flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                    isActive
                      ? 'bg-blue-50 text-blue-700'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                {item.label}
              </NavLink>
            );
          })}
        </nav>

        <div className="border-t border-slate-200 p-3 text-xs text-slate-500">
          <div className="flex items-center justify-between">
            <span>Engine</span>
            <span className="font-mono text-slate-700">PuLP CBC 2.9</span>
          </div>
          <div className="mt-1 flex items-center justify-between">
            <span>Namespace</span>
            <span className="font-mono text-slate-700">{namespace}</span>
          </div>
          {clusterHealth?.read_only_mode && (
            <div className="mt-2 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-center font-medium text-amber-800">
              Read-Only Mode Active
            </div>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Bar */}
        <header className="flex h-14 items-center justify-between gap-4 border-b border-slate-200 bg-white px-4 lg:px-6">
          <div className="flex items-center gap-3">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
              Operating Mode
            </span>
            <div className="inline-flex rounded-md border border-slate-200 bg-slate-100 p-0.5">
              <button
                type="button"
                onClick={() => setMode('simulation')}
                className={`flex items-center gap-1.5 rounded px-3 py-1 text-xs font-medium transition-colors ${
                  mode === 'simulation'
                    ? 'bg-white text-blue-700 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <Activity className="h-3.5 w-3.5" />
                Simulation
              </button>
              <button
                type="button"
                onClick={() => setMode('kubernetes')}
                className={`flex items-center gap-1.5 rounded px-3 py-1 text-xs font-medium transition-colors ${
                  mode === 'kubernetes'
                    ? 'bg-white text-emerald-700 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <Server className="h-3.5 w-3.5" />
                Live Kubernetes
              </button>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {/* Cluster Connection Pill */}
            <div className="flex items-center gap-2 rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs">
              <span
                className={`h-2 w-2 rounded-full ${
                  clusterHealth?.connected ? 'bg-emerald-500' : 'bg-slate-400'
                }`}
              />
              <span className="font-medium text-slate-700">
                {clusterHealth?.connected
                  ? `K8s Connected (${clusterHealth.ready_node_count}/${clusterHealth.worker_node_count} workers)`
                  : 'K8s Offline'}
              </span>
              {clusterHealth?.connected && (
                <span
                  className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                    clusterHealth.metrics_server_available
                      ? 'bg-emerald-100 text-emerald-800'
                      : 'bg-amber-100 text-amber-800'
                  }`}
                >
                  {clusterHealth.metrics_server_available ? 'metrics-server' : 'fallback'}
                </span>
              )}
            </div>

            <button
              type="button"
              onClick={refreshCluster}
              title="Refresh cluster state"
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
          </div>
        </header>

        {/* Mobile Nav */}
        <div className="flex overflow-x-auto border-b border-slate-200 bg-white px-2 py-1.5 md:hidden">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                `shrink-0 rounded px-2.5 py-1 text-xs font-medium ${
                  isActive ? 'bg-blue-50 text-blue-700' : 'text-slate-600'
                }`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </div>

        <main className="flex-1 p-4 lg:p-6">{children}</main>
      </div>
    </div>
  );
};
