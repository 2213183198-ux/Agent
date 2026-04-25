export type SessionItem = {
  session_id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
  message_count: number;
};

export type MessageItem = {
  message_id: string;
  session_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  trace_id: string | null;
  created_at: string;
};

export type SessionDetail = {
  session: SessionItem;
  messages: MessageItem[];
};

export type TraceStep = {
  step: number;
  tool: string;
  duration_ms: number;
  output_preview?: unknown;
};

export type TraceDetail = {
  trace_id: string;
  session_id: string;
  message_id: string | null;
  steps: TraceStep[];
  final_sql: string | null;
  result_json: Array<Record<string, unknown>> | null;
  chart_json: Record<string, unknown> | null;
  report_md: string | null;
  llm_tokens: number | null;
  duration_ms: number | null;
  status: string;
  error_msg: string | null;
  created_at: string;
  finished_at: string | null;
};

export type AnalyzeResponse = {
  trace_id: string;
  session_id: string;
  status: string;
  report: string | null;
  sql: string | null;
  chart: Record<string, unknown> | null;
  chart_type: string | null;
  result_preview: Array<Record<string, unknown>>;
  trace: {
    steps: TraceStep[];
    duration_ms: number;
    status: string;
    error: string | null;
  };
};
