import { useEffect, useState, type FormEvent } from "react";
import { Check, FlaskConical, Plus, RefreshCw, Server, ShieldCheck } from "lucide-react";
import { api } from "../api/client";
import DeleteModal from "../components/DeleteModal";
import { EmptyState, getErrorMessage, LoadingState, Modal, Notice, PageHeader, StatusBadge } from "../components/ui";
import type { AuthMode, Provider, ProviderCreate, ProviderMode, ProviderTestResult } from "../types";

const dynamicMapping = {
  request_template: {
    model_id: "{{model}}",
    prompt_items: "{{messages}}",
    temperature: "{{temperature}}",
    max_tokens: "{{max_tokens}}",
  },
  message_item_template: { speaker: "{{role}}", text: "{{content}}" },
  role_map: { user: "human", assistant: "ai" },
  response: {
    content: "$.result.reply_text",
    finish_reason: "$.result.stop_code",
    blocked: "$.result.blocked",
    prompt_tokens: "$.stats.in_tok",
    completion_tokens: "$.stats.out_tok",
    error_message: "$.err.detail",
  },
  finish_reason_map: { done: "stop", safety_stop: "content_filter" },
  omit_null: true,
};

const emptyForm = {
  name: "",
  mode: "openai_compatible" as ProviderMode,
  base_url: "",
  endpoint_path: "/v1/chat/completions",
  auth_mode: "none" as AuthMode,
  auth_key_name: "",
  api_key: "",
  timeout_seconds: "30",
  is_active: true,
};

export default function ProvidersPage() {
  const [providers, setProviders] = useState<Provider[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [selectedTest, setSelectedTest] = useState<Provider | null>(null);
  const [selectedDelete, setSelectedDelete] = useState<Provider | null>(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function load() {
    setLoading(true);
    setError("");
    try {
      setProviders(await api.providers());
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, []);

  async function createProvider(payload: ProviderCreate): Promise<string | null> {
    setSaving(true);
    setSuccess("");
    try {
      await api.createProvider(payload);
      setShowCreate(false);
      setSuccess("เพิ่มผู้ให้บริการเรียบร้อยแล้ว");
      await load();
      return null;
    } catch (err) {
      return getErrorMessage(err);
    } finally {
      setSaving(false);
    }
  }

  async function removeProvider(provider: Provider) {
    await api.deleteProvider(provider.id);
    setSelectedDelete(null);
    setSuccess(`ลบ Provider ${provider.name} เรียบร้อยแล้ว`);
    await load();
  }

  return (
    <>
      <PageHeader
        eyebrow="CONNECTIONS"
        title="Providers"
        description="เชื่อมต่อและทดสอบผู้ให้บริการ AI ที่ Gateway จะส่งคำขอไปหา"
        action={<button className="button button-primary" onClick={() => setShowCreate(true)}><Plus size={17} /> เพิ่ม Provider</button>}
      />
      {error ? <Notice onDismiss={() => setError("")}>{error}</Notice> : null}
      {success ? <Notice tone="success" onDismiss={() => setSuccess("")}>{success}</Notice> : null}
      <div className="summary-strip">
        <div className="summary-icon"><Server size={18} /></div>
        <div><strong>{providers.length} Providers</strong><span>จัดการ endpoint, authentication และทดสอบการเชื่อมต่อ</span></div>
        <button className="icon-button summary-refresh" onClick={() => void load()} disabled={loading} aria-label="รีเฟรช"><RefreshCw className={loading ? "spin" : ""} size={16} /></button>
      </div>
      <section className="provider-grid">
        {loading ? <div className="panel"><LoadingState /></div> : providers.length === 0 ? (
          <div className="panel provider-empty"><EmptyState title="No providers yet" description="เพิ่มการเชื่อมต่อเพื่อให้ Gateway ส่งคำขอไปยังโมเดลได้" /><button className="button button-primary" onClick={() => setShowCreate(true)}><Plus size={16} /> เพิ่ม Provider</button></div>
        ) : providers.map((provider) => (
          <article className="provider-card" key={provider.id}>
            <div className="provider-card-top">
              <div className="provider-logo"><Server size={19} /></div>
              <StatusBadge active={provider.is_active} />
            </div>
            <h2>{provider.name}</h2>
            <div className="provider-mode">{provider.mode === "openai_compatible" ? "OpenAI-compatible" : "Dynamic JSON"}</div>
            <div className="provider-endpoint">
              <span>ENDPOINT</span>
              <code title={`${provider.base_url}${provider.endpoint_path}`}>{provider.base_url}{provider.endpoint_path}</code>
            </div>
            <div className="provider-card-meta">
              <span><ShieldCheck size={15} /> {provider.auth_mode === "none" ? "ไม่ใช้ Auth" : `${provider.auth_mode} authentication`}</span>
              <span>{provider.has_api_key ? "มี API key" : "ไม่มี API key"}</span>
            </div>
            <div className="provider-card-footer">
              <span>Timeout <b>{provider.timeout_seconds}s</b></span>
              <div className="provider-card-actions">
                <button className="button button-secondary button-small" onClick={() => setSelectedTest(provider)}><FlaskConical size={15} /> ทดสอบ</button>
                <button className="button button-danger button-small" title={`ลบ ${provider.name}`} onClick={() => { setSelectedDelete(provider); setSuccess(""); }}>ลบ</button>
              </div>
            </div>
          </article>
        ))}
      </section>
      {selectedDelete ? (
        <DeleteModal
          title="Delete Provider"
          name={selectedDelete.name}
          detail="ต้องลบโมเดลของ provider นี้ให้หมดก่อนจึงจะลบได้"
          onClose={() => setSelectedDelete(null)}
          onDelete={() => removeProvider(selectedDelete)}
        />
      ) : null}
      {showCreate ? <CreateProviderModal onClose={() => setShowCreate(false)} onSubmit={createProvider} saving={saving} /> : null}
      {selectedTest ? <ProviderTestModal provider={selectedTest} onClose={() => setSelectedTest(null)} /> : null}
    </>
  );
}

function CreateProviderModal({
  onClose,
  onSubmit,
  saving,
}: {
  onClose: () => void;
  onSubmit: (payload: ProviderCreate) => Promise<string | null>;
  saving: boolean;
}) {
  const [form, setForm] = useState(emptyForm);
  const [mappingText, setMappingText] = useState(JSON.stringify(dynamicMapping, null, 2));
  const [formError, setFormError] = useState("");
  const update = <K extends keyof typeof emptyForm>(key: K, value: (typeof emptyForm)[K]) =>
    setForm((current) => ({ ...current, [key]: value }));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError("");
    let mapping: Record<string, unknown> = {};
    if (form.mode === "dynamic_json") {
      try {
        const parsed: unknown = JSON.parse(mappingText);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          throw new Error("Mapping ต้องเป็น JSON object");
        }
        mapping = parsed as Record<string, unknown>;
      } catch (err) {
        setFormError(err instanceof Error ? err.message : "Mapping JSON ไม่ถูกต้อง");
        return;
      }
    }
    const error = await onSubmit({
      name: form.name.trim(),
      mode: form.mode,
      base_url: form.base_url.trim(),
      endpoint_path: form.endpoint_path.trim(),
      auth_mode: form.auth_mode,
      auth_key_name: form.auth_key_name.trim() || null,
      api_key: form.api_key || null,
      timeout_seconds: Number(form.timeout_seconds),
      mapping,
      is_active: form.is_active,
    });
    if (error) setFormError(error);
  }

  return (
    <Modal title="Add Provider" onClose={onClose}>
      <form className="modal-form" onSubmit={submit}>
        {formError ? <div className="form-error" role="alert">{formError}</div> : null}
        <div className="form-grid">
          <label className="field"><span>ชื่อ Provider</span><input required maxLength={100} value={form.name} onChange={(event) => update("name", event.target.value)} placeholder="เช่น openai-prod" /></label>
          <label className="field"><span>โหมดการเชื่อมต่อ</span><select value={form.mode} onChange={(event) => {
            const mode = event.target.value as ProviderMode;
            setForm((current) => ({ ...current, mode, endpoint_path: mode === "openai_compatible" ? "/v1/chat/completions" : "/custom/generate" }));
          }}><option value="openai_compatible">OpenAI-compatible</option><option value="dynamic_json">Dynamic JSON</option></select></label>
          <label className="field field-full"><span>Base URL</span><input required type="url" value={form.base_url} onChange={(event) => update("base_url", event.target.value)} placeholder="https://api.example.com" /></label>
          <label className="field field-full"><span>Endpoint path</span><input required value={form.endpoint_path} onChange={(event) => update("endpoint_path", event.target.value)} placeholder="/v1/chat/completions" /></label>
          <label className="field"><span>รูปแบบ Authentication</span><select value={form.auth_mode} onChange={(event) => update("auth_mode", event.target.value as AuthMode)}><option value="none">ไม่ใช้ Authentication</option><option value="bearer">Bearer token</option><option value="header">Custom header</option><option value="query">Query parameter</option></select></label>
          <label className="field"><span>Timeout (วินาที)</span><input required type="number" min="0.1" max="300" step="0.1" value={form.timeout_seconds} onChange={(event) => update("timeout_seconds", event.target.value)} /></label>
          {form.auth_mode === "header" || form.auth_mode === "query" ? <label className="field field-full"><span>ชื่อ Header / Query parameter</span><input required value={form.auth_key_name} onChange={(event) => update("auth_key_name", event.target.value)} placeholder="เช่น x-api-key" /></label> : null}
          {form.auth_mode !== "none" ? <label className="field field-full"><span>Provider API key</span><input required type="password" autoComplete="new-password" value={form.api_key} onChange={(event) => update("api_key", event.target.value)} placeholder="คีย์จะถูกเข้ารหัสก่อนบันทึก" /></label> : null}
          {form.mode === "dynamic_json" ? <label className="field field-full"><span>Mapping JSON</span><textarea className="code-textarea" rows={12} value={mappingText} onChange={(event) => setMappingText(event.target.value)} spellCheck={false} /></label> : null}
        </div>
        <label className="checkbox-row"><input type="checkbox" checked={form.is_active} onChange={(event) => update("is_active", event.target.checked)} /><span>เปิดใช้งาน Provider ทันที</span></label>
        <div className="modal-actions"><button className="button button-secondary" type="button" onClick={onClose}>ยกเลิก</button><button className="button button-primary" disabled={saving}><Plus size={16} /> {saving ? "กำลังบันทึก..." : "เพิ่ม Provider"}</button></div>
      </form>
    </Modal>
  );
}

function ProviderTestModal({ provider, onClose }: { provider: Provider; onClose: () => void }) {
  const [model, setModel] = useState("test-model");
  const [message, setMessage] = useState("hello");
  const [result, setResult] = useState<ProviderTestResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function test(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError("");
    setResult(null);
    try {
      setResult(await api.testProvider(provider.id, model, message));
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <Modal title={`Test ${provider.name}`} onClose={onClose}>
      <form className="modal-form" onSubmit={test}>
        <div className="form-grid">
          <label className="field"><span>Model สำหรับทดสอบ</span><input required value={model} onChange={(event) => setModel(event.target.value)} /></label>
          <label className="field"><span>ข้อความทดสอบ</span><input required value={message} onChange={(event) => setMessage(event.target.value)} /></label>
        </div>
        {error ? <div className="form-error">{error}</div> : null}
        {result ? (
          <div className={`test-result ${result.ok ? "test-success" : "test-failure"}`}>
            <div className="test-result-title">{result.ok ? <><Check size={17} /> เชื่อมต่อสำเร็จ</> : <>ทดสอบไม่สำเร็จ · HTTP {result.status_code ?? "—"}</>}</div>
            <div className="test-result-meta">{result.provider} · {result.mode} · {result.latency_ms} ms</div>
            {result.content ? <div className="test-result-content">{result.content}</div> : null}
            {result.error ? <pre>{JSON.stringify(result.error, null, 2)}</pre> : null}
            {result.usage ? <div className="test-result-meta">Tokens: {JSON.stringify(result.usage)}</div> : null}
          </div>
        ) : null}
        <div className="modal-actions"><button className="button button-secondary" type="button" onClick={onClose}>ปิด</button><button className="button button-primary" disabled={loading}><FlaskConical size={16} /> {loading ? "กำลังทดสอบ..." : "ทดสอบ Provider"}</button></div>
      </form>
    </Modal>
  );
}
