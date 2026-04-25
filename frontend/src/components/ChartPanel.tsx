import Plotly from "plotly.js-dist-min";
import createPlotlyComponent from "react-plotly.js/factory";

const Plot = createPlotlyComponent(Plotly);
type LayoutRecord = Record<string, unknown>;
type ResultRow = Record<string, unknown>;

type Props = {
  chart: Record<string, unknown> | null;
  chartType: string | null;
  resultRows: ResultRow[] | null;
};

function asRecord(value: unknown): LayoutRecord {
  return typeof value === "object" && value !== null ? (value as LayoutRecord) : {};
}

function formatKpiLabel(key: string): string {
  return key.replace(/_/g, " ");
}

function formatKpiValue(key: string, value: number): string {
  const lowerKey = key.toLowerCase();
  if (/(rate|ratio|pct|percent)/.test(lowerKey)) {
    return `${(value * 100).toLocaleString("zh-CN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}%`;
  }

  if (Number.isInteger(value)) {
    return value.toLocaleString("zh-CN");
  }

  return value.toLocaleString("zh-CN", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  });
}

function buildKpiItems(rows: ResultRow[] | null): Array<{ key: string; value: string }> {
  if (!rows || rows.length === 0) return [];

  const firstRow = rows[0];
  return Object.entries(firstRow)
    .filter(([, value]) => typeof value === "number" && Number.isFinite(value))
    .slice(0, 4)
    .map(([key, value]) => ({
      key,
      value: formatKpiValue(key, value as number),
    }));
}

function chartBadgeClass(chartType: string | null): string {
  if (chartType === "bar") return "status-badge badge-bar";
  if (chartType === "line") return "status-badge badge-line";
  return "status-badge badge-default";
}

function chartLabel(chartType: string | null): string {
  if (chartType === "bar") return "柱状图";
  if (chartType === "line") return "折线图";
  if (chartType === "scatter") return "散点图";
  return chartType || "无图表";
}

export function ChartPanel({ chart, chartType, resultRows }: Props) {
  const backendLayout = asRecord(chart?.layout);
  const backendFont = asRecord(backendLayout.font);
  const backendMargin = asRecord(backendLayout.margin);
  const backendXAxis = asRecord(backendLayout.xaxis);
  const backendYAxis = asRecord(backendLayout.yaxis);
  const backendLegend = asRecord(backendLayout.legend);
  const backendXAxisTickFont = asRecord(backendXAxis.tickfont);
  const backendYAxisTickFont = asRecord(backendYAxis.tickfont);
  const backendLegendFont = asRecord(backendLegend.font);
  const kpiItems = buildKpiItems(resultRows);
  const showKpiFootnote = !!resultRows && resultRows.length > 1 && kpiItems.length > 0;

  return (
    <div className="chart-container">
      <div className="chart-header">
        <div className="chart-title-group">
          <span className="section-eyebrow">可视化</span>
          <span className="section-title">数据图表</span>
        </div>
        {chartType && (
          <span className={chartBadgeClass(chartType)}>
            {chartLabel(chartType)}
          </span>
        )}
      </div>

      {kpiItems.length > 0 && (
        <div className="kpi-section">
          <div className="kpi-bar">
            {kpiItems.map((item) => (
              <div key={item.key} className="kpi-card">
                <div className="kpi-label">{formatKpiLabel(item.key)}</div>
                <div className="kpi-value">{item.value}</div>
              </div>
            ))}
          </div>
          {showKpiFootnote && (
            <div className="kpi-footnote">基于结果首行展示 · 共 {resultRows?.length} 行</div>
          )}
        </div>
      )}

      {chart ? (
        <Plot
          className="plot-frame"
          data={(chart.data as never[]) || []}
          layout={{
            autosize: true,
            ...backendLayout,
            paper_bgcolor: "rgba(0,0,0,0)",
            plot_bgcolor: "rgba(0,0,0,0)",
            colorway: ["#1f8f57", "#2d6cdf", "#d9911b", "#7b4dd8", "#cf5f39", "#0a9396"],
            font: {
              ...backendFont,
              color: "#173126",
              family: "IBM Plex Sans, sans-serif",
            },
            margin: {
              l: 48,
              r: 20,
              t: 48,
              b: 48,
              ...backendMargin,
            },
            xaxis: {
              ...backendXAxis,
              gridcolor: "rgba(19,32,24,0.08)",
              linecolor: "rgba(19,32,24,0.14)",
              tickfont: {
                ...backendXAxisTickFont,
                color: "#708070",
              },
            },
            yaxis: {
              ...backendYAxis,
              gridcolor: "rgba(19,32,24,0.08)",
              linecolor: "rgba(19,32,24,0.14)",
              tickfont: {
                ...backendYAxisTickFont,
                color: "#708070",
              },
            },
            legend: {
              ...backendLegend,
              font: {
                ...backendLegendFont,
                color: "#4f6157",
              },
              bgcolor: "rgba(0,0,0,0)",
            },
          }}
          config={{ displayModeBar: false, responsive: true }}
          useResizeHandler
          style={{ width: "100%", minHeight: 280 }}
        />
      ) : (
        <div className="panel-empty chart-placeholder">
          <div className="panel-empty-icon chart-placeholder-icon">📈</div>
          <div className="panel-empty-title">暂无图表</div>
          <div className="panel-empty-copy">提交分析问题后，系统将在此展示可视化结果</div>
        </div>
      )}
    </div>
  );
}
