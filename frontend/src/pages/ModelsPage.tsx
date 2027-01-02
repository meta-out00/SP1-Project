import { useEffect, useState, type FormEvent } from "react";
import { Boxes, Plus, Star } from "lucide-react";
import { api } from "../api/client";
import DeleteModal from "../components/DeleteModal";
import { EmptyState, getErrorMessage, LoadingState, Modal, Notice, PageHeader, StatusBadge } from "../components/ui";
import type { Model, Provider } from "../types";

export default function ModelsPage() {
  const [models, setModels] = useState<Model[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [selectedDelete, setSelectedDelete] = useState<Model | null>(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function load() {
    setLoading(true);
    setError("");
    try {
      const [modelRows, providerRows] = await Promise.all([api.models(), api.providers()]);
      setModels(modelRows);
      setProviders(providerRows);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, []);

  async function createModel(data: {
    provider_id: number;
    model_name: string;
    display_name: string | null;
    real_model_name: string;
    is_default: boolean;
    is_active: boolean;
  }): Promise<string | null> {
    setSuccess("");
    try {
      await api.createModel(data);
      setShowCreate(false);
      setSuccess("เพิ่มโมเดลเรียบร้อยแล้ว");
      await load();
      return null;
    } catch (err) {
      return getErrorMessage(err);
    }
  }

  async function removeModel(model: Model) {
    await api.deleteModel(model.id);
    setSelectedDelete(null);
    setSuccess(`ลบ Model ${model.model_name} เรียบร้อยแล้ว`);
    await load();
  }

  return (
    <>
      <PageHeader
        eyebrow="MODEL CATALOG"
        title="Models"
        description="กำหนดชื่อโมเดลสำหรับ client และผูกกับ provider ที่ให้บริการ"
        action={<button className="button button-primary" onClick={() => setShowCreate(true)} disabled={!providers.length}><Plus size={17} /> เพิ่ม Model</button>}
      />
      {error ? <Notice onDismiss={() => setError("")}>{error}</Notice> : null}
      {success ? <Notice tone="success" onDismiss={() => setSuccess("")}>{success}</Notice> : null}
      <div className="data-scope-note"><Boxes size={15} /> โมเดลเริ่มต้นจะถูกเลือกเมื่อ client ไม่ระบุชื่อโมเดล และ backend จะเพิ่มสิทธิ์ให้ทุก role</div>
      <section className="panel table-panel">
        <div className="panel-heading"><div><h2>Model Inventory</h2><p>{models.length} โมเดลที่กำหนดไว้ใน Gateway</p></div><span className="result-count">{models.length} models</span></div>
        {loading ? <LoadingState /> : models.length === 0 ? <EmptyState title="No models yet" description="เพิ่ม provider ก่อน แล้วจึงเพิ่มโมเดลที่ต้องการเปิดให้ใช้งาน" /> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Client Model</th><th>Provider</th><th>Provider Model</th><th>Status</th><th>Default</th><th>Created</th><th /></tr></thead>
              <tbody>
                {models.map((model) => (
                  <tr key={model.id}>
                    <td><div className="primary-cell">{model.display_name || model.model_name}<code>{model.model_name}</code></div></td>
                    <td><span className="provider-inline"><span className="provider-inline-mark"><Boxes size={13} /></span>{model.provider_name}</span></td>
                    <td><code className="request-id">{model.real_model_name}</code></td>
                    <td><StatusBadge active={model.is_active} /></td>
                    <td>{model.is_default ? <span className="default-model"><Star size={14} fill="currentColor" /> Default</span> : "—"}</td>
                    <td>{new Intl.DateTimeFormat("th-TH", { dateStyle: "medium" }).format(new Date(model.created_at))}</td>
                    <td><button className="button button-danger button-small" disabled={model.is_default} title={model.is_default ? "ลบโมเดลเริ่มต้นไม่ได้ ต้องตั้งโมเดลอื่นเป็นค่าเริ่มต้นก่อน" : `ลบ ${model.model_name}`} onClick={() => { setSelectedDelete(model); setSuccess(""); }}>ลบ</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {selectedDelete ? (
        <DeleteModal
          title="Delete Model"
          name={selectedDelete.model_name}
          detail="ทุก role จะเรียกโมเดลนี้ไม่ได้อีก ส่วน usage log ยังอยู่แต่จะไม่ระบุชื่อโมเดล"
          onClose={() => setSelectedDelete(null)}
          onDelete={() => removeModel(selectedDelete)}
        />
      ) : null}
      {showCreate ? <CreateModelModal providers={providers} onClose={() => setShowCreate(false)} onSubmit={createModel} /> : null}
    </>
  );
}

function CreateModelModal({
  providers,
  onClose,
  onSubmit,
}: {
  providers: Provider[];
  onClose: () => void;
  onSubmit: (data: {
    provider_id: number;
    model_name: string;
    display_name: string | null;
    real_model_name: string;
    is_default: boolean;
    is_active: boolean;
  }) => Promise<string | null>;
}) {
  const [providerId, setProviderId] = useState(providers[0]?.id.toString() ?? "");
  const [modelName, setModelName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [realModelName, setRealModelName] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [isActive, setIsActive] = useState(true);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    try {
      const error = await onSubmit({
        provider_id: Number(providerId),
        model_name: modelName.trim(),
        display_name: displayName.trim() || null,
        real_model_name: realModelName.trim(),
        is_default: isDefault,
        is_active: isActive,
      });
      setFormError(error ?? "");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title="Add Model" onClose={onClose}>
      <form className="modal-form" onSubmit={submit}>
        {formError ? <div className="form-error" role="alert">{formError}</div> : null}
        <div className="form-grid">
          <label className="field field-full"><span>Provider</span><select required value={providerId} onChange={(event) => setProviderId(event.target.value)}>{providers.map((provider) => <option key={provider.id} value={provider.id}>{provider.name} · {provider.mode}</option>)}</select></label>
          <label className="field"><span>Model name (alias)</span><input required maxLength={150} value={modelName} onChange={(event) => setModelName(event.target.value)} placeholder="เช่น team/gpt" /></label>
          <label className="field"><span>Display name (ไม่บังคับ)</span><input maxLength={150} value={displayName} onChange={(event) => setDisplayName(event.target.value)} placeholder="เช่น GPT Team" /></label>
          <label className="field field-full"><span>ชื่อโมเดลจริงที่ Provider รับ</span><input required maxLength={150} value={realModelName} onChange={(event) => setRealModelName(event.target.value)} placeholder="เช่น gpt-4o-mini" /></label>
        </div>
        <label className="checkbox-row"><input type="checkbox" checked={isDefault} onChange={(event) => setIsDefault(event.target.checked)} /><span>ตั้งเป็นโมเดลเริ่มต้น</span></label>
        <label className="checkbox-row"><input type="checkbox" checked={isActive} onChange={(event) => setIsActive(event.target.checked)} /><span>เปิดใช้งานโมเดล</span></label>
        {isDefault ? <div className="inline-hint">การตั้งค่าโมเดลเริ่มต้นจะเปิดสิทธิ์ให้ทุก role ที่มีอยู่</div> : null}
        <div className="modal-actions"><button type="button" className="button button-secondary" onClick={onClose}>ยกเลิก</button><button className="button button-primary" disabled={saving}><Plus size={16} /> {saving ? "กำลังบันทึก..." : "เพิ่ม Model"}</button></div>
      </form>
    </Modal>
  );
}
