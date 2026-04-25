import ReactMarkdown from "react-markdown";

type Props = {
  report: string | null;
  sql: string | null;
};

export function ReportPanel({ report, sql }: Props) {
  if (!report && !sql) {
    return (
      <div className="panel-empty report-placeholder">
        <div className="panel-empty-icon">📋</div>
        <div className="panel-empty-title">暂无分析报告</div>
        <div className="panel-empty-copy">提交问题后，系统将在此生成 Markdown 分析报告和查询 SQL</div>
      </div>
    );
  }

  return (
    <div className="report-section">
      {report && (
        <div className="markdown-body">
          <ReactMarkdown>{report}</ReactMarkdown>
        </div>
      )}

      {sql && (
        <div className="sql-section">
          <div className="sql-label">
            <span className="sql-label-dot" />
            最终生成 SQL
          </div>
          <pre className="sql-pre">{sql}</pre>
        </div>
      )}
    </div>
  );
}
