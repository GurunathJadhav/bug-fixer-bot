import {
  ArcElement,
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Legend,
  LineElement,
  LinearScale,
  PointElement,
  Tooltip,
} from "chart.js";
import { Bar, Doughnut, Line } from "react-chartjs-2";

ChartJS.register(CategoryScale, LinearScale, BarElement, PointElement, LineElement, ArcElement, Tooltip, Legend);

const PALETTE = ["#38bdf8", "#22c55e", "#f59e0b", "#818cf8", "#ef4444", "#ec4899", "#14b8a6"];

interface ChartCardProps {
  title: string;
  badge?: string;
  type: "bar" | "line" | "doughnut";
  labels: string[];
  datasets: { label?: string; data: number[]; backgroundColor?: string | string[] }[];
  emptyText?: string;
  onPointClick?: (label: string, datasetLabel: string) => void;
}

export function ChartCard({ title, badge, type, labels, datasets, emptyText = "No data yet.", onPointClick }: ChartCardProps) {
  const isRadial = type === "doughnut";
  const hasData =
    labels.length > 0 &&
    datasets.some((ds) => (isRadial ? ds.data.some((v) => v > 0) : ds.data.length > 0));

  const styledDatasets = datasets.map((ds, idx) => ({
    ...ds,
    backgroundColor: ds.backgroundColor || (isRadial ? PALETTE : PALETTE[idx % PALETTE.length]),
    borderColor: type === "line" ? PALETTE[idx % PALETTE.length] : undefined,
    borderRadius: type === "bar" ? 6 : undefined,
    tension: type === "line" ? 0.32 : undefined,
  }));

  const options = {
    responsive: true,
    maintainAspectRatio: false,
    onClick: (_evt: unknown, elements: { index: number; datasetIndex: number }[]) => {
      if (onPointClick && elements.length > 0) {
        const el = elements[0];
        onPointClick(labels[el.index] || "", datasets[el.datasetIndex]?.label || "");
      }
    },
    plugins: {
      legend: { labels: { color: "#94a3b8", boxWidth: 12 } },
    },
    scales: isRadial
      ? undefined
      : {
          x: { ticks: { color: "#94a3b8" }, grid: { display: false } },
          y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.1)" }, beginAtZero: true },
        },
  };

  return (
    <div className="card">
      <h3 className="card-title">
        <span>{title}</span>
        {badge && <span className="badge">{badge}</span>}
      </h3>
      <div className="chart-box" style={{ cursor: onPointClick && hasData ? "pointer" : "default" }}>
        {!hasData ? (
          <div className="chart-empty">{emptyText}</div>
        ) : type === "doughnut" ? (
          <Doughnut data={{ labels, datasets: styledDatasets }} options={options} />
        ) : type === "line" ? (
          <Line data={{ labels, datasets: styledDatasets }} options={options} />
        ) : (
          <Bar data={{ labels, datasets: styledDatasets }} options={options} />
        )}
      </div>
    </div>
  );
}
