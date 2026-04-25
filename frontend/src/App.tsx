import { useEffect, useState } from "react";

import { analyzeQuestion, getSessionDetail, getTraceDetail, listSessions } from "./api/client";
import { ChartPanel } from "./components/ChartPanel";
import { ChatInput } from "./components/ChatInput";
import { MessageList } from "./components/MessageList";
import { ReportPanel } from "./components/ReportPanel";
import { SessionList } from "./components/SessionList";
import { TracePanel } from "./components/TracePanel";
import type { SessionDetail, SessionItem, TraceDetail } from "./types";

function findLatestTraceId(detail: SessionDetail | null): string | null {
  if (!detail) return null;
  for (let i = detail.messages.length - 1; i >= 0; i--) {
    const traceId = detail.messages[i].trace_id;
    if (traceId) return traceId;
  }
  return null;
}

function findChartType(trace: TraceDetail | null): string | null {
  if (!trace) return null;
  const pythonStep = trace.steps.find((s) => s.tool === "execute_python");
  if (pythonStep && typeof pythonStep.output_preview === "object" && pythonStep.output_preview !== null) {
    const t = (pythonStep.output_preview as { chart_type?: unknown }).chart_type;
    if (typeof t === "string") return t;
  }
  const data = trace.chart_json?.data;
  if (Array.isArray(data) && data.length > 0) {
    const firstType = (data[0] as { type?: unknown }).type;
    if (typeof firstType === "string") return firstType;
  }
  return null;
}

type ResultTab = "chart" | "report" | "trace";

function pickDefaultTab(trace: TraceDetail | null): ResultTab {
  if (!trace) return "chart";
  if (trace.chart_json) return "chart";
  if (trace.report_md) return "report";
  return "trace";
}

export default function App() {
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [sessionDetail, setSessionDetail] = useState<SessionDetail | null>(null);
  const [traceDetail, setTraceDetail] = useState<TraceDetail | null>(null);
  const [loadingSessions, setLoadingSessions] = useState(true);
  const [loadingSessionDetail, setLoadingSessionDetail] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<ResultTab>("chart");

  async function refreshSessions() {
    setLoadingSessions(true);
    try {
      const next = await listSessions();
      setSessions(next);
      return next;
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载会话列表失败。");
      return [];
    } finally {
      setLoadingSessions(false);
    }
  }

  async function loadSession(sessionId: string, preferredTraceId?: string | null) {
    setLoadingSessionDetail(true);
    setError(null);
    try {
      const detail = await getSessionDetail(sessionId);
      setSessionDetail(detail);
      setSelectedSessionId(sessionId);
      const traceId = preferredTraceId ?? findLatestTraceId(detail);
      if (traceId) {
        const trace = await getTraceDetail(sessionId, traceId);
        setTraceDetail(trace);
        setActiveTab(pickDefaultTab(trace));
      } else {
        setTraceDetail(null);
        setActiveTab(pickDefaultTab(null));
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "加载会话详情失败。");
    } finally {
      setLoadingSessionDetail(false);
    }
  }

  useEffect(() => {
    void (async () => {
      const next = await refreshSessions();
      if (next.length > 0) await loadSession(next[0].session_id);
    })();
  }, []);

  async function handleAnalyze(question: string) {
    setSubmitting(true);
    setError(null);
    try {
      const response = await analyzeQuestion({
        session_id: selectedSessionId ?? undefined,
        question,
      });
      await refreshSessions();
      await loadSession(response.session_id, response.trace_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "分析请求失败。");
    } finally {
      setSubmitting(false);
    }
  }

  const report = traceDetail?.report_md ?? null;
  const sql = traceDetail?.final_sql ?? null;
  const chart = traceDetail?.chart_json ?? null;
  const chartType = findChartType(traceDetail);

  // 状态徽标配置
  const traceStatus = traceDetail?.status;
  const statusLabel =
    traceStatus === "success" ? "分析完成" :
    traceStatus === "error"   ? "执行异常" :
    traceStatus === "running" ? "运行中"   :
    submitting                ? "分析中"   : "就绪";

  return (
    <>
      {/* 顶部导航栏 */}
      <header className="topbar">
        <div className="topbar-brand">
          <div className="topbar-logo">EA</div>
          <div>
            <div className="topbar-title">电商经营分析 Agent</div>
            <div className="topbar-subtitle">混合式 · 可审计 · 固定电商域</div>
          </div>
        </div>
        <div className="topbar-divider" />
        <span className="topbar-tech">LangGraph · FastAPI · PostgreSQL</span>
        <div className="topbar-spacer" />
        <div className="topbar-badge">
          <span className="topbar-badge-dot" />
          {statusLabel}
        </div>
      </header>

      {/* 主体三栏 */}
      <div className="app-body">

        {/* 左侧边栏 */}
        <SessionList
          sessions={sessions}
          selectedSessionId={selectedSessionId}
          loading={loadingSessions}
          onSelect={(id) => {
            setSelectedSessionId(id);
            setSessionDetail(null);
            setTraceDetail(null);
            void loadSession(id);
          }}
        />

        {/* 主内容：消息流 + 输入 */}
        <div className="main-content">
          <div className="messages-area">
            <MessageList
              messages={sessionDetail?.messages ?? []}
              activeTraceId={traceDetail?.trace_id ?? null}
              loading={loadingSessionDetail}
              submitting={submitting}
            />
          </div>
          {error && <div className="error-bar">{error}</div>}
          <ChatInput disabled={submitting} onSubmit={handleAnalyze} />
        </div>

        {/* 右侧结果面板 */}
        <div className="right-panel">
          {/* 标签切换 */}
          <div className="result-tabs">
            {(
              [
                { key: "chart",  label: "图表",   indicator: chart ? "●" : null },
                { key: "report", label: "报告",   indicator: report ? "●" : null },
                { key: "trace",  label: "执行轨迹", indicator: traceDetail ? "●" : null },
              ] as { key: ResultTab; label: string; indicator: string | null }[]
            ).map(({ key, label, indicator }) => (
              <button
                key={key}
                type="button"
                className={`result-tab${activeTab === key ? " is-active" : ""}`}
                onClick={() => setActiveTab(key)}
              >
                {label}
                {indicator && (
                  <span className={`result-tab-indicator${activeTab === key ? " is-active" : ""}`}>{indicator}</span>
                )}
              </button>
            ))}
          </div>

          {/* 标签内容 */}
          <div className="result-content">
            {activeTab === "chart" && (
              <ChartPanel chart={chart} chartType={chartType} resultRows={traceDetail?.result_json ?? null} />
            )}
            {activeTab === "report" && (
              <ReportPanel report={report} sql={sql} />
            )}
            {activeTab === "trace" && (
              <TracePanel trace={traceDetail} />
            )}
          </div>
        </div>
      </div>
    </>
  );
}
