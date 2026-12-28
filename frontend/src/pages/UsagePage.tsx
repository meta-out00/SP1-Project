import { useEffect, useMemo, useState } from "react";
import { Activity, ArrowUpRight, Clock3, RefreshCw, Zap } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { EmptyState, formatNumber, getErrorMessage, LoadingState, Notice, PageHeader } from "../components/ui";
import type { RequestLog } from "../types";

export default function UsagePage() {
  const [logs, setLogs] = useState<RequestLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function load() {
    setLoading(true);
    setError("");
    try {
      setLogs(await api.usageLogs({ limit: 200, offset: 0 }));
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  const summary = useMemo(() => {
    const successful = logs.filter((log) => log.status_code >= 200 && log.status_code < 300).length;
    const tokens = logs.reduce((total, log) => total + log.input_tokens + log.output_tokens, 0);
    const averageLatency = logs.length
      ? Math.round(logs.reduce((total, log) => total + log.latency_ms, 0) / logs.length)
      : 0;
    const now = new Date();
    const days = Array.from({ length: 7 }, (_, index) => {
      const date = new Date(now);
      date.setDate(now.getDate() - (6 - index));
      date.setHours(0, 0, 0, 0);
      return { date, requests: 0, tokens: 0 };
    });
    for (const log of logs) {
      const date = new Date(log.created_at);
      date.setHours(0, 0, 0, 0);
      const bucket = days.find((day) => day.date.getTime() === date.getTime());
      if (bucket) {
        bucket.requests += 1;
        bucket.tokens += log.input_tokens + log.output_tokens;
      }
    }
    return { successful, failed: logs.length - successful, tokens, averageLatency, days };
  }, [logs]);

  const maxDaily = Math.max(1, ...summary.days.map((day) => day.requests));

  return (
    <>
      <PageHeader
        eyebrow="ANALYTICS"
        title="Usage Overview"
        description="ติดตามคำขอและปริมาณ token จากบันทึกล่าสุดของ Gateway"
        action={
          <button className="button button-secondary" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={16} className={loading ? "spin" : ""} />
            รีเฟรช
          </button>
        }
      />
      {error ? <Notice>{error}</Notice> : null}
      <div className="data-scope-note">
        <Activity size={15} />
        แสดงข้อมูลจากคำขอล่าสุด สูงสุด 200 รายการ
      </div>

      {loading ? <LoadingState /> : (
        <>
          <section className="metric-grid">
            <MetricCard
              icon={<Activity size={19} />}
              label="Total Requests"
              value={formatNumber(logs.length)}
              detail="ในรายการที่โหลด"
              tone="blue"
            />
            <MetricCard
              icon={<ArrowUpRight size={19} />}
              label="Successful"
              value={formatNumber(summary.successful)}
              detail={logs.length ? `${Math.round((summary.successful / logs.length) * 100)}% ของรายการ` : "ยังไม่มีข้อมูล"}
              tone="green"
            />
            <MetricCard
              icon={<Zap size={19} />}
              label="Total Tokens"
              value={formatNumber(summary.tokens)}
              detail="input + output"
              tone="violet"
            />
            <MetricCard
              icon={<Clock3 size={19} />}
              label="Average Latency"
              value={`${formatNumber(summary.averageLatency)} ms`}
              detail="ต่อคำขอที่โหลด"
              tone="amber"
            />
          </section>

          <section className="panel usage-chart-panel">
            <div className="panel-heading">
              <div>
                <h2>Daily Requests</h2>
                <p>7 วันล่าสุดจาก log ที่ดึงมา</p>
              </div>
              <Link className="text-link" to="/usage-logs">ดูบันทึกทั้งหมด <ArrowUpRight size={15} /></Link>
            </div>
            {logs.length === 0 ? <EmptyState title="No usage data yet" description="เมื่อมีคำขอผ่าน Gateway รายการจะปรากฏที่นี่" /> : (
              <div className="chart-area" role="img" aria-label="Daily requests over the last 7 days">
                <div className="chart-y-labels"><span>{maxDaily}</span><span>{Math.ceil(maxDaily / 2)}</span><span>0</span></div>
                <div className="chart-columns">
                  {summary.days.map((day) => (
                    <div className="chart-column" key={day.date.toISOString()}>
                      <div className="chart-bar-wrap">
                        <div
                          className="chart-bar"
                          style={{ height: `${day.requests ? Math.max(7, (day.requests / maxDaily) * 100) : 0}%` }}
                          title={`${day.requests} คำขอ · ${formatNumber(day.tokens)} tokens`}
                        />
                      </div>
                      <span>{new Intl.DateTimeFormat("th-TH", { day: "numeric", month: "short" }).format(day.date)}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>

          <section className="panel recent-panel">
            <div className="panel-heading">
              <div><h2>Recent Requests</h2><p>สถานะและข้อมูลการประมวลผล</p></div>
              <Link className="text-link" to="/usage-logs">เปิดบันทึก <ArrowUpRight size={15} /></Link>
            </div>
            {logs.length === 0 ? <EmptyState title="No request logs" description="ข้อมูลจะปรากฏหลังมีการเรียกใช้งาน API" /> : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Request ID</th><th>Time</th><th>Status</th><th>Tokens</th><th>Latency</th></tr>
                  </thead>
                  <tbody>
                    {logs.slice(0, 6).map((log) => (
                      <tr key={log.id}>
                        <td><code className="request-id">{log.request_id}</code></td>
                        <td>{new Intl.DateTimeFormat("th-TH", { dateStyle: "medium", timeStyle: "short" }).format(new Date(log.created_at))}</td>
                        <td><span className={`http-status ${log.status_code < 400 ? "http-ok" : "http-error"}`}>{log.status_code}</span></td>
                        <td>{formatNumber(log.input_tokens + log.output_tokens)}</td>
                        <td>{formatNumber(log.latency_ms)} ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <div className="metric-footnote">
            <span className="status-dot status-dot-green" />
            {formatNumber(summary.failed)} คำขอมีสถานะผิดพลาดจาก {formatNumber(logs.length)} รายการ
          </div>
        </>
      )}
    </>
  );
}

function MetricCard({
  icon,
  label,
  value,
  detail,
  tone,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  detail: string;
  tone: string;
}) {
  return (
    <article className="metric-card">
      <div className={`metric-icon metric-${tone}`}>{icon}</div>
      <div className="metric-label">{label}</div>
      <div className="metric-value">{value}</div>
      <div className="metric-detail">{detail}</div>
    </article>
  );
}
