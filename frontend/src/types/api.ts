export type OperatingMode = 'simulation' | 'kubernetes';

export type MethodName =
  | 'first_fit'
  | 'best_fit'
  | 'ilp_no_interference'
  | 'ilp_no_migration'
  | 'ilp_full'
  | 'rocams_2024'
  | 'li_2024'
  | 'two_stage_2022'
  | 'yan_2022'
  | 'tetris_2024';

export type InterferenceSource = 'proxy' | 'matrix';

export type ExperimentStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';

export interface NodeInfo {
  name: string;
  role: 'worker' | 'control-plane';
  ready: boolean;
  allocatable_cpu: number;
  allocatable_mem_mib: number;
  logical_cpu: number;
  logical_mem_mib: number;
  used_cpu: number | null;
  used_mem_mib: number | null;
  requested_cpu: number;
  requested_mem_mib: number;
  cpu_utilization_pct: number | null;
  mem_utilization_pct: number | null;
  pod_count: number;
  metrics_available: boolean;
}

export interface PodInfo {
  name: string;
  workload: string;
  namespace: string;
  node_name: string | null;
  phase: string;
  ready: boolean;
  profile: string;
  requested_cpu: number;
  requested_mem_mib: number;
  live_cpu: number | null;
  live_mem_mib: number | null;
  metrics_source: 'metrics-server' | 'requests-fallback' | 'unavailable';
  ops_per_core?: number | null;
}

export interface ClusterMetricsResponse {
  source: 'kubernetes';
  timestamp: string;
  namespace: string;
  metrics_server_available: boolean;
  stale_or_fallback_count: number;
  measured_pod_count: number;
  total_pod_count: number;
  total_cpu_capacity: number;
  total_mem_capacity_mib: number;
  total_cpu_used: number;
  total_mem_used_mib: number;
  cpu_utilization_pct: number;
  mem_utilization_pct: number;
  nodes: NodeInfo[];
  pods: PodInfo[];
}

export interface ClusterHealthResponse {
  connected: boolean;
  read_only_mode: boolean;
  namespace: string;
  metrics_server_available: boolean;
  worker_node_count: number;
  ready_node_count: number;
  running_pod_count: number;
  active_operation: string | null;
  error: string | null;
  checked_at: string;
}

export interface MigrationDiff {
  container: string;
  from_node: string | null;
  to_node: string;
  cpu: number;
  mem_mib: number;
  migration_cost: number;
}

export interface NodeUtilizationSummary {
  node: string;
  cpu_capacity: number;
  mem_capacity_mib: number;
  cpu_used: number;
  mem_used_mib: number;
  cpu_pct: number;
  mem_pct: number;
  containers: string[];
}

export interface ObjectiveBreakdown {
  w1_nodes_term: number;
  w2_interference_term: number;
  w3_migration_term: number;
  total_objective: number;
}

export interface OptimizeRequest {
  mode: OperatingMode;
  method: MethodName;
  interference_source: InterferenceSource;
  w1_nodes: number;
  w2_interference: number;
  w3_migration: number;
  headroom_ratio: number;
  time_limit_seconds: number;
  max_ilp_containers?: number | null;
  num_containers?: number;
  num_nodes?: number | null;
  node_cpu?: number | null;
  node_mem_mib?: number | null;
  seed?: number;
  namespace?: string;
}

export interface OptimizeResponse {
  run_id: string;
  mode: OperatingMode;
  method: MethodName;
  interference_source: InterferenceSource;
  status: string;
  solve_time_sec: number;
  locks_relaxed: boolean;
  nodes_used: number;
  total_nodes: number;
  total_interference: number;
  migration_count: number;
  migration_cost: number;
  objective_breakdown: ObjectiveBreakdown;
  current_placement: Record<string, string>;
  proposed_placement: Record<string, string>;
  migrations: MigrationDiff[];
  containers: Record<string, { cpu: number; mem: number; profile?: string }>;
  before_utilization: NodeUtilizationSummary[];
  after_utilization: NodeUtilizationSummary[];
  created_at: string;
  migration_note: string;
}

export interface ApplyPlacementResponse {
  applied: boolean;
  namespace: string;
  migrated_workloads: string[];
  rollout_ready: boolean;
  results: {
    workload: string;
    target_node: string;
    status: 'migrated' | 'unchanged' | 'failed';
    detail?: string | null;
  }[];
  current_placement: Record<string, string>;
  timestamp: string;
  note: string;
}

export interface SchedulerHistoryItem {
  run_id: string;
  mode: OperatingMode;
  method: string;
  status: string;
  nodes_used: number;
  total_interference: number;
  migration_count: number;
  migration_cost: number;
  solve_time_sec: number;
  created_at: string;
  applied: boolean;
}

export interface SimulationExperimentRequest {
  name?: string;
  scales: number[];
  num_seeds: number;
  seed_start: number;
  num_steps: number;
  methods: MethodName[];
  w1_nodes: number;
  w2_interference: number;
  w3_migration: number;
  node_cpu: number;
  node_mem_mib: number;
  headroom_ratio: number;
  hysteresis_steps: number;
  change_threshold: number;
  time_limit_seconds: number;
  max_ilp_containers: number;
  interference_source: InterferenceSource;
  run_scalability_probe: boolean;
}

export interface KubernetesExperimentRequest {
  name?: string;
  methods: MethodName[];
  seeds: number[];
  num_containers: number;
  num_steps: number;
  settle_seconds: number;
  interference_source: InterferenceSource;
  namespace: string;
  cleanup_after: boolean;
  approved: boolean;
}

export interface ExperimentMetadata {
  experiment_id: string;
  kind: 'simulation' | 'kubernetes' | 'research_benchmark' | 'k8s_research_benchmark';
  name: string;
  status: ExperimentStatus;
  progress_pct: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  pid: number | null;
  exit_code: number | null;
  error: string | null;
  config: Record<string, unknown>;
  result_dir: string;
  has_results: boolean;
}

export interface ExperimentLogsResponse {
  experiment_id: string;
  status: ExperimentStatus;
  stdout: string;
  stderr: string;
}

export interface ExperimentResultsResponse {
  experiment_id: string;
  kind: 'simulation' | 'kubernetes' | 'research_benchmark' | 'k8s_research_benchmark';
  status: ExperimentStatus;
  metadata: Record<string, unknown>;
  summary: Record<string, unknown>[];
  runs: Record<string, unknown>[];
  scalability: Record<string, unknown>[];
  traces: Record<string, Record<string, unknown>[]>;
}

export interface PlatformConfigSchema {
  default_node_cpu: number;
  default_node_mem_mib: number;
  headroom_ratio: number;
  w1_nodes: number;
  w2_interference: number;
  w3_migration: number;
  change_threshold: number;
  hysteresis_steps: number;
  time_limit_seconds: number;
  max_ilp_containers: number;
  greedy_fallback_enabled: boolean;
  fallback_on_timeout: boolean;
  interference_source: InterferenceSource;
  matrix_path: string;
  sim_num_containers: number;
  sim_num_steps: number;
  sim_seed: number;
  read_only_mode: boolean;
  raw_config: Record<string, unknown>;
}
