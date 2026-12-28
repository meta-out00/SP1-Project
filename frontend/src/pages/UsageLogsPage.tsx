import { useEffect, useState, type FormEvent } from "react";
import { Download, Filter, RotateCcw } from "lucide-react";
import { api } from "../api/client";
import { EmptyState, formatDate, formatNumber, getErrorMessage, LoadingState, Notice, PageHeader } from "../components/ui";
import type { ApiKey, Model, RequestLog } from "../types";

const PAGE_SIZE = 50;

export default function UsageLogsPage() {
  const [logs, setLogs] = useState<RequestLog[]>([]);
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [models, setModels] = useState<Model[]>([]);
  const [filters, setFilters] = useState({ api_key_id: "", model_id: "", status_code: "", error_code: "" });
  const [applied, setApplied] = useState(filters);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    void Promise.all([api.apiKeys(), api.models()])
      .then(([keyRows, modelRows]) => {
        setKeys(keyRows);
        setModels(modelRows);
      })
      .catch((err: unknown) => setError(getErrorMessage(err)));
  }, []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    api.usageLogs({
      limit: PAGE_SIZE,
      offset,
      api_key_id: applied.api_key_id ? Number(applied.api_key_id) : undefined,
      model_id: applied.model_id ? Number(applied.model_id) : undefined,
      status_code: applied.status_code ? Number(applied.status_code) : undefined,
      error_code: applied.error_code.trim() || undefined,
    }).then((rows) => {
      if (active) setLogs(rows);
    }).catch((err: unknown) => {
      if (active) setError(getErrorMessage(err));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [applied, offset]);

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setOffset(0);
    setApplied(filters);
  }

  function resetFilters() {
    const empty = { api_key_id: "", model_id: "", status_code: "", error_code: "" };
    setFilters(empty);
    setApplied(empty);
    setOffset(0);
  }

  function exportCsv() {
    const columns: (keyof RequestLog)[] = [
      "request_id", "created_at", "api_key_id", "model_id", "provider_id",
      "status_code", "input_tokens", "output_tokens", "latency_ms", "is_stream", "error_code",
    ];
    const csv = [
      columns.join(","),
      ...logs.map((row) => columns.map((column) => csvCell(row[column])).join(",")),
    ].join("\r\n");
    const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `gateway-logs-${new Date().toISOString().slice(0, 10)}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <>
      <PageHeader
        eyebrow="OBSERVABILITY"
        title="Usage Logs"
        description="ตรวจสอบสถานะ, token และเวลาตอบกลับของแต่ละคำขอ"
        action={
          <button className="button button-secondary" onClick={exportCsv} disabled={!logs.length}>
            <Download size={16} /> ส่งออก CSV
          </button>
        }
      />
      {error ? <Notice>{error}</Notice> : null}
      <form className="panel filter-panel" onSubmit={applyFilters}>
        <div className="filter-title"><Filter size={17} /><strong>Filters</strong></div>
        <div className="filter-grid">
          <label className="field">
            <span>Virtual key</span>
            <select value={filters.api_key_id} onChange={(event) => setFilters({ ...filters, api_key_id: event.target.value })}>
              <option value="">ทั้งหมด</option>
              {keys.map((key) => <option key={key.id} value={key.id}>{key.owner_label} · {key.key_prefix}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Model</span>
            <select value={filters.model_id} onChange={(event) => setFilters({ ...filters, model_id: event.target.value })}>
              <option value="">ทั้งหมด</option>
              {models.map((model) => <option key={model.id} value={model.id}>{model.model_name}</option>)}
            </select>
          </label>
          <label className="field">
            <span>HTTP status</span>
            <input inputMode="numeric" placeholder="เช่น 429" value={filters.status_code} onChange={(event) => setFilters({ ...filters, status_code: event.target.value })} />
          </label>
          <label className="field">
            <span>Error code</span>
            <input placeholder="เช่น RATE_LIMITED" value={filters.error_code} onChange={(event) => setFilters({ ...filters, error_code: event.target.value })} />
          </label>
        </div>
        <div className="filter-actions">
          <button className="button button-primary" type="submit"><Filter size={15} /> ใช้ตัวกรอง</button>
          <button className="button button-ghost" type="button" onClick={resetFilters}><RotateCcw size={15} /> ล้างตัวกรอง</button>
        </div>
      </form>

      <section className="panel table-panel">
        <div className="panel-heading">
          <div><h2>Request Logs</h2><p>Backend ส่งข้อมูลครั้งละไม่เกิน 200 รายการ</p></div>
          <span className="result-count">{loading ? "กำลังโหลด" : `${formatNumber(logs.length)} รายการ`}</span>
        </div>
        {loading ? <LoadingState /> : logs.length === 0 ? (
          <EmptyState title="No matching requests" description="ลองเปลี่ยนตัวกรองหรือกลับมาตรวจสอบภายหลัง" />
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Request</th><th>Time</th><th>Key ID</th><th>Model ID</th><th>Status</th><th>Token Input</th><th>Token Output</th><th>Latency</th><th>Type</th><th>Error</th></tr>
                </thead>
                <tbody>
                  {logs.map((log) => (
                    <tr key={log.id}>
                      <td><code className="request-id">{log.request_id}</code></td>
                      <td>{formatDate(log.created_at)}</td>
                      <td>{log.api_key_id ?? "—"}</td>
                      <td>{log.model_id ?? "—"}</td>
                      <td><span className={`http-status ${log.status_code < 400 ? "http-ok" : "http-error"}`}>{log.status_code}</span></td>
                      <td>{formatNumber(log.input_tokens)}</td>
                      <td>{formatNumber(log.output_tokens)}</td>
                      <td>{formatNumber(log.latency_ms)} ms</td>
                      <td>{log.is_stream ? "Stream" : "ปกติ"}</td>
                      <td>{log.error_code ? <code className="error-code">{log.error_code}</code> : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="pagination">
              <span>รายการ {formatNumber(offset + 1)}–{formatNumber(offset + logs.length)}</span>
              <div>
                <button className="button button-secondary button-small" onClick={() => setOffset((value) => Math.max(0, value - PAGE_SIZE))} disabled={offset === 0}>ก่อนหน้า</button>
                <button className="button button-secondary button-small" onClick={() => setOffset((value) => value + PAGE_SIZE)} disabled={logs.length < PAGE_SIZE}>ถัดไป</button>
              </div>
            </div>
          </>
        )}
      </section>
    </>
  );
}

function csvCell(value: unknown): string {
  const text = value === null || value === undefined ? "" : String(value);
  return `"${text.replaceAll('"', '""')}"`;
}
