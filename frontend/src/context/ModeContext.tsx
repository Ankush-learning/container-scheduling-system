import React, { createContext, useContext, useEffect, useState } from 'react';
import { fetchClusterHealth, fetchClusterMetrics } from '../api/client';
import type {
  ClusterHealthResponse,
  ClusterMetricsResponse,
  OperatingMode,
  OptimizeResponse,
} from '../types/api';

interface ModeContextValue {
  mode: OperatingMode;
  setMode: (mode: OperatingMode) => void;
  namespace: string;
  setNamespace: (ns: string) => void;
  clusterHealth: ClusterHealthResponse | null;
  clusterMetrics: ClusterMetricsResponse | null;
  latestPlacement: Record<OperatingMode, OptimizeResponse | null>;
  setLatestPlacementForMode: (mode: OperatingMode, res: OptimizeResponse) => void;
  refreshCluster: () => Promise<void>;
}

const ModeContext = createContext<ModeContextValue | null>(null);

export const ModeProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [mode, setMode] = useState<OperatingMode>('simulation');
  const [namespace, setNamespace] = useState<string>('placement-workloads');
  const [clusterHealth, setClusterHealth] = useState<ClusterHealthResponse | null>(null);
  const [clusterMetrics, setClusterMetrics] = useState<ClusterMetricsResponse | null>(null);
  const [latestPlacement, setLatestPlacement] = useState<Record<OperatingMode, OptimizeResponse | null>>({
    simulation: null,
    kubernetes: null,
  });

  const refreshCluster = async () => {
    try {
      const h = await fetchClusterHealth(namespace);
      setClusterHealth(h);
      if (h.connected) {
        const m = await fetchClusterMetrics(namespace);
        setClusterMetrics(m);
      } else {
        setClusterMetrics(null);
      }
    } catch {
      setClusterHealth(null);
      setClusterMetrics(null);
    }
  };

  useEffect(() => {
    refreshCluster();
    const timer = setInterval(refreshCluster, 8000);
    return () => clearInterval(timer);
  }, [namespace]);

  // WebSocket live updates when in kubernetes mode
  useEffect(() => {
    if (mode !== 'kubernetes') return;
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws/cluster?namespace=${encodeURIComponent(namespace)}`;
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(wsUrl);
      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.health) setClusterHealth(data.health);
          if (data.metrics) setClusterMetrics(data.metrics);
        } catch {
          // ignore parse errors
        }
      };
    } catch {
      // fallback to polling
    }
    return () => {
      if (ws && ws.readyState <= WebSocket.OPEN) {
        ws.close();
      }
    };
  }, [mode, namespace]);

  const setLatestPlacementForMode = (m: OperatingMode, res: OptimizeResponse) => {
    setLatestPlacement((prev) => ({ ...prev, [m]: res }));
  };

  return (
    <ModeContext.Provider
      value={{
        mode,
        setMode,
        namespace,
        setNamespace,
        clusterHealth,
        clusterMetrics,
        latestPlacement,
        setLatestPlacementForMode,
        refreshCluster,
      }}
    >
      {children}
    </ModeContext.Provider>
  );
};

export const useMode = (): ModeContextValue => {
  const ctx = useContext(ModeContext);
  if (!ctx) throw new Error('useMode must be used within ModeProvider');
  return ctx;
};
