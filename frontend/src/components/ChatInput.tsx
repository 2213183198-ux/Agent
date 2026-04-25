import { FormEvent, useState } from "react";

type Props = {
  disabled?: boolean;
  onSubmit: (question: string) => Promise<void> | void;
};

const SUGGESTIONS = [
  "最近 8 周退款率趋势如何",
  "按渠道看 GMV 和客单价",
  "销量最高的品类有哪些",
  "上周活动 GMV 贡献如何",
];

export function ChatInput({ disabled = false, onSubmit }: Props) {
  const [question, setQuestion] = useState("");

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const value = question.trim();
    if (!value || disabled) return;
    await onSubmit(value);
    setQuestion("");
  }

  return (
    <form className="input-area" onSubmit={handleSubmit}>
      <div className="input-suggestions">
        {SUGGESTIONS.map((s) => (
          <button
            key={s}
            type="button"
            className="suggestion-chip"
            onClick={() => setQuestion(s)}
            disabled={disabled}
          >
            {s}
          </button>
        ))}
      </div>
      <div className="input-row">
        <textarea
          className="chat-textarea"
          placeholder="输入经营分析问题，例如：最近 8 周退款率趋势如何"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          rows={3}
          disabled={disabled}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <button
          className="submit-button"
          type="submit"
          disabled={disabled || !question.trim()}
        >
          {disabled ? "分析中..." : "发送"}
        </button>
      </div>
      <div className="input-hint">Ctrl/⌘ + Enter 快速发送 · 混合路线 + 轨迹审计</div>
    </form>
  );
}
