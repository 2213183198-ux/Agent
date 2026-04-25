import ReactMarkdown from "react-markdown";
import type { MessageItem } from "../types";

type Props = {
  messages: MessageItem[];
  activeTraceId: string | null;
  loading?: boolean;
  submitting?: boolean;
};

function formatRole(role: MessageItem["role"]): string {
  if (role === "user") return "我";
  if (role === "assistant") return "AI";
  return "系统";
}

function formatTime(value: string): string {
  return new Date(value).toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function MessageList({ messages, activeTraceId, loading = false, submitting = false }: Props) {
  if (loading) {
    return (
      <div className="messages-empty">
        <div className="loading-indicator">
          <div className="loading-dots">
            <div className="loading-dot" />
            <div className="loading-dot" />
            <div className="loading-dot" />
          </div>
          加载会话...
        </div>
      </div>
    );
  }

  if (messages.length === 0) {
    return (
      <div className="messages-empty">
        <div className="messages-empty-icon">📊</div>
        <div className="messages-empty-title">开始经营分析</div>
        <div className="messages-empty-sub">
          输入自然语言问题，系统将自动生成 SQL、图表和分析报告
        </div>
      </div>
    );
  }

  return (
    <>
      {messages.map((msg) => {
        const active = activeTraceId !== null && msg.trace_id === activeTraceId;
        const renderMarkdown = msg.role === "assistant";
        return (
          <article
            key={msg.message_id}
            className={`message-card role-${msg.role}${active ? " is-active" : ""}`}
          >
            <div className="message-avatar">{formatRole(msg.role)}</div>
            <div>
              <div className={`message-bubble role-${msg.role}`}>
                {renderMarkdown ? (
                  <div className="message-markdown">
                    <ReactMarkdown>{msg.content}</ReactMarkdown>
                  </div>
                ) : (
                  msg.content
                )}
              </div>
              <div className="message-meta">{formatTime(msg.created_at)}</div>
            </div>
          </article>
        );
      })}
      {submitting && (
        <div className="message-card role-assistant message-card-loading">
          <div className="message-avatar message-avatar-loading">
            AI
          </div>
          <div className="loading-indicator">
            <div className="loading-dots">
              <div className="loading-dot" />
              <div className="loading-dot" />
              <div className="loading-dot" />
            </div>
            分析中...
          </div>
        </div>
      )}
    </>
  );
}
