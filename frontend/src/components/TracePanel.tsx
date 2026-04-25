import { useState } from "react";
import type { TraceDetail } from "../types";

type Props = {
  trace: TraceDetail | null;
};

const TOOL_LABELS: Record<string, string> = {
  resolve_followup: "追问解析",
  select_schema:    "选表",
  nl2sql:           "生成 SQL",
  execute_sql:      "执行 SQL",
  fix_sql:          "修复 SQL",
  execute_python:   "生成图表",
  generate_report:  "生成报告",
  save_trace:       "保存轨迹",
};

function statusBadgeClass(status: string): string {
  if (status === "success")  return "status-badge badge-success";
  if (status === "error")    return "status-badge badge-error";
  if (status === "running")  return "status-badge badge-info";
  if (status === "rejected") return "status-badge badge-reject";
  return "status-badge badge-default";
}

function statusLabel(status: string): string {
  if (status === "success")  return "成功";
  if (status === "error")    return "失败";
  if (status === "running")  return "运行中";
  if (status === "rejected") return "越界拒绝";
  return "空闲";
}

export function TracePanel({ trace }: Props) {
  const [openSteps, setOpenSteps] = useState<Set<number>>(new Set());

  function toggleStep(step: number) {
    setOpenSteps((prev) => {
      const next = new Set(prev);
      if (next.has(step)) next.delete(step);
      else next.add(step);
      return next;
    });
  }

  if (!trace) {
    return (
      <div className="panel-empty trace-placeholder">
        <div className="panel-empty-icon">🔍</div>
        <div className="panel-empty-title">暂无执行轨迹</div>
        <div className="panel-empty-copy">提交分析问题后，可在此查看完整的 Agent 执行步骤</div>
      </div>
    );
  }

  return (
    <div className="trace-section">
      {/* 状态概览 */}
      <div className="trace-meta-row">
        <div className="trace-meta-item">
          <span className="trace-meta-label">状态</span>
          <span>
            <span className={statusBadgeClass(trace.status)}>
              {statusLabel(trace.status)}
            </span>
          </span>
        </div>
        <div className="trace-meta-item">
          <span className="trace-meta-label">耗时</span>
          <span className="trace-meta-value">{trace.duration_ms ?? 0} ms</span>
        </div>
        <div className="trace-meta-item">
          <span className="trace-meta-label">Token</span>
          <span className="trace-meta-value">{trace.llm_tokens ?? 0}</span>
        </div>
        <div className="trace-meta-item">
          <span className="trace-meta-label">步骤数</span>
          <span className="trace-meta-value">{trace.steps.length}</span>
        </div>
      </div>

      {/* 错误信息 */}
      {trace.error_msg && (
        <div className="trace-error">{trace.error_msg}</div>
      )}

      {/* 步骤列表 */}
      <div className="trace-steps">
        {trace.steps.map((step) => {
          const isOpen = openSteps.has(step.step);
          const isDone = true; // 已完成的步骤
          return (
            <div
              key={`${step.step}-${step.tool}`}
              className={`trace-step${isDone ? " step-done" : ""}${isOpen ? " is-open" : ""}`}
            >
              <div
                className="trace-step-header"
                onClick={() => toggleStep(step.step)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") toggleStep(step.step);
                }}
              >
                <span className="trace-step-num">{step.step}</span>
                <span className="trace-step-name">
                  {TOOL_LABELS[step.tool] ?? step.tool}
                </span>
                <span className="trace-step-duration">{step.duration_ms} ms</span>
                <span className="trace-step-arrow">▶</span>
              </div>
              <div className="trace-step-body">
                <pre className="trace-step-pre">
                  {JSON.stringify(step.output_preview ?? null, null, 2)}
                </pre>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
