import type { SessionItem } from "../types";

type Props = {
  sessions: SessionItem[];
  selectedSessionId: string | null;
  loading?: boolean;
  onSelect: (sessionId: string) => void;
};

function formatTime(value: string): string {
  return new Date(value).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function SessionList({ sessions, selectedSessionId, loading = false, onSelect }: Props) {
  return (
    <aside className="sidebar">
      <div className="sidebar-header">
        <div className="sidebar-eyebrow">会话历史</div>
        <div className="sidebar-title">
          <span>分析记录</span>
          <span className="session-count-badge">{sessions.length}</span>
        </div>
      </div>
      <div className="sidebar-list">
        {loading && sessions.length === 0 && (
          <span className="sidebar-state">加载中...</span>
        )}
        {!loading && sessions.length === 0 && (
          <span className="sidebar-state">暂无会话记录</span>
        )}
        {sessions.map((s) => {
          const active = s.session_id === selectedSessionId;
          return (
            <button
              key={s.session_id}
              type="button"
              className={`session-card${active ? " is-active" : ""}`}
              onClick={() => onSelect(s.session_id)}
            >
              <span className="session-card-title">{s.title || "未命名会话"}</span>
              <div className="session-card-meta">
                <span>{s.message_count} 条</span>
                <span>·</span>
                <span>{formatTime(s.updated_at)}</span>
              </div>
            </button>
          );
        })}
      </div>
    </aside>
  );
}
