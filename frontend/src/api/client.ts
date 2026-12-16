import axios from 'axios';
import type {
  ApplyPlacementResponse,
  ClusterHealthResponse,
  ClusterMetricsResponse,
  ExperimentLogsResponse,
  ExperimentMetadata,
  ExperimentResultsResponse,
  KubernetesExperimentRequest,
  OptimizeRequest,
  OptimizeResponse,
  PlatformConfigSchema,
  SchedulerHistoryItem,
  SimulationExperimentRequest,
} from '../types/api';

export const api = axios.create({
  baseURL: '/api',
  timeout: 30000,
});

export const fetchHealth = async () => (await api.get('/health')).data;

export const fetchClusterHealth = async (namespace?: string): Promise<ClusterHealthResponse> =>
  (await api.get('/cluster/health', { params: namespace ? { namespace } : {} })).data;

export const fetchClusterMetrics = async (namespace?: string): Promise<ClusterMetricsResponse> =>
  (await api.get('/cluster/metrics', { params: namespace ? { namespace } : {} })).data;

export const optimizePlacement = async (req: OptimizeRequest): Promise<OptimizeResponse> =>
  (await api.post('/scheduler/optimize', req)).data;

export const previewPlacement = async (req: OptimizeRequest): Promise<OptimizeResponse> =>
  (await api.post('/scheduler/preview', req)).data;

export const fetchLatestPlacement = async (mode?: string): Promise<OptimizeResponse> =>
  (await api.get('/scheduler/placement', { params: mode ? { mode } : {} })).data;

export const fetchSchedulerHistory = async (): Promise<SchedulerHistoryItem[]> =>
  (await api.get('/scheduler/history')).data;

export const applyPlacement = async (payload: {
  proposed_placement: Record<string, string>;
  approved: boolean;
  namespace?: string;
  wait_for_rollout?: boolean;
}): Promise<ApplyPlacementResponse> => (await api.post('/scheduler/apply', payload)).data;

export const launchSimulation = async (
  req: SimulationExperimentRequest,
): Promise<ExperimentMetadata> => (await api.post('/experiments/simulation', req)).data;

export const launchKubernetesExperiment = async (
  req: KubernetesExperimentRequest,
): Promise<ExperimentMetadata> => (await api.post('/experiments/kubernetes', req)).data;

export const launchResearchBenchmark = async (req: {
  name?: string;
  scales: number[];
  num_seeds: number;
  seed_start: number;
  num_steps: number;
  time_limit_seconds: number;
}): Promise<ExperimentMetadata> => (await api.post('/experiments/research-benchmark', req)).data;

export const launchK8sResearchBenchmark = async (req: {
  name?: string;
  seeds: number[];
  num_containers: number;
  num_steps: number;
  settle_seconds: number;
  interference_source: 'proxy' | 'matrix';
  namespace: string;
  time_limit_seconds: number;
  cleanup_after: boolean;
  approved: boolean;
}): Promise<ExperimentMetadata> => (await api.post('/experiments/k8s-research-benchmark', req)).data;

export const fetchExperiments = async (): Promise<ExperimentMetadata[]> =>
  (await api.get('/experiments')).data;

export const fetchExperiment = async (id: string): Promise<ExperimentMetadata> =>
  (await api.get(`/experiments/${id}`)).data;

export const fetchExperimentLogs = async (id: string): Promise<ExperimentLogsResponse> =>
  (await api.get(`/experiments/${id}/logs`)).data;

export const fetchExperimentResults = async (id: string): Promise<ExperimentResultsResponse> =>
  (await api.get(`/experiments/${id}/results`)).data;

export const cancelExperiment = async (id: string): Promise<ExperimentMetadata> =>
  (await api.post(`/experiments/${id}/cancel`)).data;

export const fetchAnalyticsSummary = async () => (await api.get('/analytics/summary')).data;

export const fetchAnalyticsComparison = async (params: {
  source?: 'simulation' | 'kubernetes';
  experiment_id?: string;
  scale?: number;
  method?: string;
}) => (await api.get('/analytics/comparison', { params })).data;

export const fetchAnalyticsScalability = async (experiment_id?: string) =>
  (await api.get('/analytics/scalability', { params: experiment_id ? { experiment_id } : {} })).data;

export const fetchAnalyticsInterference = async () =>
  (await api.get('/analytics/interference')).data;

export const fetchAnalyticsMigrations = async (params: {
  source?: 'simulation' | 'kubernetes';
  experiment_id?: string;
}) => (await api.get('/analytics/migrations', { params })).data;

export const fetchResearchBenchmark = async (scale?: number) =>
  (await api.get('/analytics/research-benchmark', { params: scale ? { scale } : {} })).data;

export const fetchConfig = async (): Promise<PlatformConfigSchema> =>
  (await api.get('/config')).data;

export const updateConfig = async (cfg: PlatformConfigSchema): Promise<PlatformConfigSchema> =>
  (await api.put('/config', cfg)).data;
