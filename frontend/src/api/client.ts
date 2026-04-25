import type { AnalyzeResponse, SessionDetail, SessionItem, TraceDetail } from "../types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) || "/api/v1";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `请求失败：${response.status}`);
  }

  return (await response.json()) as T;
}

export function listSessions(): Promise<SessionItem[]> {
  return request<SessionItem[]>("/sessions");
}

export function getSessionDetail(sessionId: string): Promise<SessionDetail> {
  return request<SessionDetail>(`/sessions/${sessionId}`);
}

export function getTraceDetail(sessionId: string, traceId: string): Promise<TraceDetail> {
  return request<TraceDetail>(`/sessions/${sessionId}/trace/${traceId}`);
}

export function analyzeQuestion(payload: {
  session_id?: string;
  question: string;
}): Promise<AnalyzeResponse> {
  return request<AnalyzeResponse>("/analyze", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
