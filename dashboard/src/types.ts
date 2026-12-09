// Shapes returned by the local API (aspire/server.py). Event, label and report field
// names are the real column names from events.csv, eval_matches.csv and evaluation.json.

export type Point = [number, number];
export type Split = 'dev' | 'test';

export interface Health {
  status: string;
  gpu: string | null;
  trackers: string[];
  model_present: boolean;
}

export type RecordingLog = Record<string, string>;

export interface VideoEntry {
  name: string;
  size_bytes: number;
  log: RecordingLog | null;
  configs: string[];
  fps?: number | null;
  frame_count?: number | null;
  width?: number;
  height?: number;
  duration_s?: number | null;
  error?: string;
}

export interface Line {
  id: string;
  p1: Point;
  p2: Point;
  positive_label: string;
  negative_label: string;
  band_px: number;
  segment_margin_px: number;
  min_track_hits: number;
  cooldown_frames: number;
}

export interface Zone {
  id: string;
  polygon: Point[];
}

export interface TrackerConfig {
  name: string;
  track_activation_threshold: number;
  lost_track_buffer: number;
  minimum_matching_threshold: number;
  minimum_consecutive_frames: number;
}

export interface PeopleSettings {
  min_seconds: number;
  exclude_riders: boolean;
  rider_share: number;
}

export type LineSettings = Pick<Line, 'band_px' | 'segment_margin_px' | 'min_track_hits' | 'cooldown_frames'>;

export interface ConfigListItem {
  name: string;
  video?: string;
  location_code?: string;
  split?: Split | null;
  error?: string;
}

export interface ConfigView {
  name: string;
  video: string;
  split: Split | null;
  locked: boolean;
  base?: string | null;
  conf: number;
  tracker: TrackerConfig;
  people: PeopleSettings;
  line_defaults: LineSettings;
  lines: Line[];
  zones: Zone[];
}

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface Job {
  id: string;
  label: string;
  status: JobStatus;
  frames_done: number;
  frames_total: number | null;
  progress: number | null;
  run_id: string | null;
  error: string | null;
}

export interface EvalRow {
  annotated: number;
  predicted: number;
  count_error: number;
  tp: number;
  fp: number;
  fn: number;
  precision: number | null;
  recall: number | null;
}

export interface Evaluation {
  annotations: string;
  tolerance_frames: number;
  frames_evaluated: number;
  per_direction: (EvalRow & { line_id: string; direction: string; abs_pct_error: number | null })[];
  overall: EvalRow & { sum_abs_direction_error: number };
}

export interface PeopleEvaluation {
  labels: string;
  tolerance_frames: number;
  hand_count: number;
  /** set when the hand count covers only the start of the clip */
  scored_until_sec?: number | null;
  system_count: number;
  count_error: number;
  abs_pct_error: number | null;
  matched_by_time: number;
  extra: number;
  missed: number;
}

export interface PeopleMatchRow {
  status: 'matched' | 'missed' | 'extra';
  label_frame: string;
  system_frame: string;
  track_id: string;
}

// One row of people.csv; every value is the CSV's text.
export interface PersonRow {
  track_id: string;
  first_frame: string;
  last_frame: string;
  first_t_sec: string;
  frames_seen: string;
  seconds: string;
  on_vehicle_share: string;
  counted: string;
  reason: string;
}

export interface MatchRow {
  line_id: string;
  direction: string;
  status: 'TP' | 'FP' | 'FN';
  gt_frame: string;
  pred_frame: string;
  track_id: string;
  delta_frames: string;
}

export interface RunRow {
  run_id: string;
  created_utc: string;
  video: string;
  location_code: string | null;
  frames: number;
  tracker: string | null;
  device: string | null;
  backend: string | null;
  fps: number | null;
  people_count: number | null;
  not_counted: { too_short: number; on_vehicle: number } | null;
  crossings: Record<string, Record<string, number>>;
  total_crossings: number | null;
  has_video: boolean;
  evaluation: PeopleEvaluation | null;
}

export interface Manifest {
  run_id: string;
  created_utc: string;
  config_file: string;
  config_hash: string;
  config: {
    video: string;
    location_code?: string;
    detector: { model: string; conf?: number; iou?: number; imgsz?: number; device?: string };
    tracker: Record<string, unknown>;
    lines?: Line[];
    zones?: Zone[];
  };
  video: { path: string; fps: number; frames_reported: number; frames_processed: number; width: number; height: number };
  model_sha256: string | null;
  detector_backend: string;
  detector_device?: string | null;
  tracker: string;
  people_settings?: PeopleSettings;
  timing: { wall_sec: number; throughput_fps: number | null; detector_ms_per_frame: number; tracker_ms_per_frame: number };
  versions: Record<string, string>;
}

export interface Summary {
  people_count?: number;
  not_counted?: { too_short: number; on_vehicle: number };
  crossings: Record<string, Record<string, number>>;
  total_crossing_events: number;
  occupancy: Record<string, { mean: number; max: number; frames: number }>;
  unique_track_ids: number;
}

export interface RunDetail {
  row: RunRow;
  manifest: Manifest;
  summary: Summary;
  checks: { check: string; ok: boolean; values: string }[];
  evaluation: Evaluation | null;
  matches: MatchRow[];
  people_evaluation: PeopleEvaluation | null;
  people_matches: PeopleMatchRow[];
  recording: RecordingLog | null;
  video_available: boolean;
  files: string[];
}

// One row of events.csv; every value is the CSV's text.
export interface EventRow {
  event_id: string;
  frame: string;
  t_sec: string;
  line_id: string;
  direction: string;
  track_id: string;
}
