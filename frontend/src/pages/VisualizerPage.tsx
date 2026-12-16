import React, { useMemo, useState } from 'react';
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from '@xyflow/react';
import { ArrowRight, Layers, Server } from 'lucide-react';
import { useMode } from '../context/ModeContext';

export const VisualizerPage: React.FC = () => {
  const { mode, clusterMetrics, latestPlacement } = useMode();
  const [viewMode, setViewMode] = useState<'current' | 'proposed'>('current');
  const opt = latestPlacement[mode];

  const { nodes, edges } = useMemo(() => {
    const flowNodes: Node[] = [];
    const flowEdges: Edge[] = [];

    const movingSet = new Set(opt?.migrations.map((m) => m.container) || []);

    // Determine node list and container assignments
    let workerList: {
      name: string;
      cpuPct: number;
      memPct: number;
      containers: { id: string; cpu: number; mem: number; moved: boolean; from?: string | null }[];
    }[] = [];

    if (viewMode === 'proposed' && opt) {
      workerList = opt.after_utilization.map((n) => ({
        name: n.node,
        cpuPct: n.cpu_pct,
        memPct: n.mem_pct,
        containers: n.containers.map((cid) => {
          const mig = opt.migrations.find((m) => m.container === cid);
          return {
            id: cid,
            cpu: opt.containers[cid]?.cpu ?? 0,
            mem: opt.containers[cid]?.mem ?? 0,
            moved: Boolean(mig),
            from: mig?.from_node,
          };
        }),
      }));
    } else if (mode === 'kubernetes' && clusterMetrics) {
      const workers = clusterMetrics.nodes.filter((n) => n.role === 'worker');
      workerList = workers.map((n) => {
        const podsOnNode = clusterMetrics.pods.filter((p) => p.node_name === n.name);
        return {
          name: n.name,
          cpuPct: n.cpu_utilization_pct ?? 0,
          memPct: n.mem_utilization_pct ?? 0,
          containers: podsOnNode.map((p) => ({
            id: p.workload,
            cpu: p.live_cpu ?? p.requested_cpu,
            mem: p.live_mem_mib ?? p.requested_mem_mib,
            moved: movingSet.has(p.workload),
          })),
        };
      });
    } else if (opt) {
      workerList = opt.before_utilization.map((n) => ({
        name: n.node,
        cpuPct: n.cpu_pct,
        memPct: n.mem_pct,
        containers: n.containers.map((cid) => ({
          id: cid,
          cpu: opt.containers[cid]?.cpu ?? 0,
          mem: opt.containers[cid]?.mem ?? 0,
          moved: movingSet.has(cid),
        })),
      }));
    }

    const colWidth = 280;
    const gapX = 40;

    workerList.forEach((w, idx) => {
      const x = idx * (colWidth + gapX) + 20;
      const height = Math.max(180, 90 + w.containers.length * 64);

      flowNodes.push({
        id: `node-${w.name}`,
        type: 'default',
        position: { x, y: 20 },
        style: {
          width: colWidth,
          height,
          backgroundColor: '#ffffff',
          border: '1px solid #cbd5e1',
          borderRadius: 8,
          padding: 12,
          textAlign: 'left',
        },
        data: {
          label: (
            <div>
              <div className="flex items-center justify-between text-xs font-semibold text-slate-900">
                <span className="flex items-center gap-1.5">
                  <Server className="h-3.5 w-3.5 text-blue-600" />
                  {w.name}
                </span>
                <span className="font-mono text-[11px] text-slate-500">
                  {w.containers.length} pods
                </span>
              </div>
              <div className="mt-1.5 grid grid-cols-2 gap-2 text-[11px] text-slate-600">
                <div>CPU: {w.cpuPct.toFixed(1)}%</div>
                <div>Mem: {w.memPct.toFixed(1)}%</div>
              </div>
            </div>
          ),
        },
      });

      w.containers.forEach((c, cIdx) => {
        flowNodes.push({
          id: `pod-${c.id}`,
          parentId: `node-${w.name}`,
          extent: 'parent',
          position: { x: 14, y: 74 + cIdx * 58 },
          style: {
            width: colWidth - 28,
            backgroundColor: c.moved ? '#eff6ff' : '#f8fafc',
            border: c.moved ? '1.5px solid #2563eb' : '1px solid #e2e8f0',
            borderRadius: 6,
            padding: '6px 10px',
            textAlign: 'left',
          },
          data: {
            label: (
              <div className="flex items-center justify-between text-xs">
                <div>
                  <span className="font-mono font-semibold text-slate-900">{c.id}</span>
                  {c.moved && (
                    <span className="ml-1.5 rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-medium text-blue-700">
                      {c.from ? `${c.from} →` : 'migrating'}
                    </span>
                  )}
                </div>
                <span className="font-mono text-[11px] text-slate-500">
                  {c.cpu.toFixed(2)}c / {Math.round(c.mem)}Mi
                </span>
              </div>
            ),
          },
        });
      });
    });

    return { nodes: flowNodes, edges: flowEdges };
  }, [mode, viewMode, clusterMetrics, opt]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Cluster Topology Visualizer</h1>
          <p className="text-sm text-slate-500">
            Interactive node and container placement map ({mode === 'kubernetes' ? 'Live Kubernetes' : 'Simulation'}).
          </p>
        </div>

        <div className="inline-flex rounded-md border border-slate-200 bg-white p-0.5">
          <button
            type="button"
            onClick={() => setViewMode('current')}
            className={`rounded px-3 py-1.5 text-xs font-medium ${
              viewMode === 'current' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Current Placement
          </button>
          <button
            type="button"
            onClick={() => setViewMode('proposed')}
            disabled={!opt}
            className={`rounded px-3 py-1.5 text-xs font-medium disabled:opacity-40 ${
              viewMode === 'proposed' ? 'bg-blue-600 text-white' : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Proposed Placement {opt ? `(${opt.migration_count} moves)` : ''}
          </button>
        </div>
      </div>

      {opt && opt.migrations.length > 0 && (
        <div className="rounded-lg border border-blue-200 bg-blue-50/70 p-3 text-xs">
          <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-blue-900">
            <Layers className="h-3.5 w-3.5" />
            Proposed Migrations ({opt.migrations.length})
          </div>
          <div className="flex flex-wrap gap-2">
            {opt.migrations.map((m) => (
              <div
                key={m.container}
                className="inline-flex items-center gap-1.5 rounded border border-blue-200 bg-white px-2.5 py-1 font-mono text-slate-800"
              >
                <span className="font-semibold">{m.container}</span>
                <span className="text-slate-400">{m.from_node || '?'}</span>
                <ArrowRight className="h-3 w-3 text-blue-600" />
                <span className="text-blue-700">{m.to_node}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="h-[560px] w-full overflow-hidden rounded-lg border border-slate-200 bg-white">
        {nodes.length > 0 ? (
          <ReactFlow nodes={nodes} edges={edges} fitView proOptions={{ hideAttribution: true }}>
            <Background color="#e2e8f0" gap={16} />
            <Controls />
            <MiniMap />
          </ReactFlow>
        ) : (
          <div className="flex h-full items-center justify-center text-sm text-slate-400">
            No nodes to display. Run an optimization in the Scheduler page or connect a Kubernetes cluster.
          </div>
        )}
      </div>
    </div>
  );
};
