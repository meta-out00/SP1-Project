import { useEffect, useState, type FormEvent } from "react";
import { Plus, ShieldCheck, UsersRound } from "lucide-react";
import { api } from "../api/client";
import DeleteModal from "../components/DeleteModal";
import { EmptyState, formatNumber, getErrorMessage, LoadingState, Modal, Notice, PageHeader, StatusBadge } from "../components/ui";
import type { Model, Role } from "../types";

export default function RolesPage() {
  const [roles, setRoles] = useState<Role[]>([]);
  const [models, setModels] = useState<Model[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [selectedDelete, setSelectedDelete] = useState<Role | null>(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function load() {
    setLoading(true);
    setError("");
    try {
      const [roleRows, modelRows] = await Promise.all([api.roles(), api.models()]);
      setRoles(roleRows);
      setModels(modelRows);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, []);

  async function createRole(payload: {
    name: string;
    display_name: string | null;
    default_quota_period: "daily" | "monthly";
    default_quota_timezone: string;
    default_quota_limit: number;
    default_rpm_limit: number | null;
    is_active: boolean;
    model_ids: number[];
  }): Promise<string | null> {
    setSuccess("");
    try {
      await api.createRole(payload);
      setShowCreate(false);
      setSuccess("สร้าง Role เรียบร้อยแล้ว");
      await load();
      return null;
    } catch (err) {
      return getErrorMessage(err);
    }
  }

  async function removeRole(role: Role) {
    await api.deleteRole(role.id);
    setSelectedDelete(null);
    setSuccess(`ลบ Role ${role.name} เรียบร้อยแล้ว`);
    await load();
  }

  return (
    <>
      <PageHeader
        eyebrow="ACCESS CONTROL"
        title="Roles & Access"
        description="จัดกลุ่มสิทธิ์โมเดลและกำหนดค่าโควตาเริ่มต้นสำหรับ API key"
        action={<button className="button button-primary" onClick={() => setShowCreate(true)}><Plus size={17} /> สร้าง Role</button>}
      />
      {error ? <Notice onDismiss={() => setError("")}>{error}</Notice> : null}
      {success ? <Notice tone="success" onDismiss={() => setSuccess("")}>{success}</Notice> : null}
      <div className="summary-strip">
        <div className="summary-icon summary-icon-violet"><ShieldCheck size={18} /></div>
        <div><strong>Role-based access</strong><span>โมเดลเริ่มต้นที่เปิดใช้งานจะถูกเพิ่มให้ Role ใหม่โดยอัตโนมัติ</span></div>
      </div>
      <section className="panel table-panel">
        <div className="panel-heading"><div><h2>Role Groups</h2><p>{roles.length} กลุ่มสิทธิ์</p></div><span className="result-count"><UsersRound size={14} /> {roles.length}</span></div>
        {loading ? <LoadingState /> : roles.length === 0 ? <EmptyState title="No roles yet" description="สร้าง Role ก่อนออก Virtual key ให้ผู้ใช้งาน" /> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Role</th><th>Default Quota</th><th>RPM Limit</th><th>Allowed Models</th><th>Status</th><th>Created</th><th /></tr></thead>
              <tbody>
                {roles.map((role) => (
                  <tr key={role.id}>
                    <td><div className="role-cell"><div className="role-avatar">{role.display_name.slice(0, 1).toUpperCase()}</div><div className="primary-cell"><strong>{role.display_name}</strong><code>{role.name}</code></div></div></td>
                    <td><strong>{formatNumber(role.default_quota_limit)}</strong><span className="muted-small"> tokens / {role.default_quota_period === "daily" ? "วัน" : "เดือน"}</span><div className="muted-small">{role.default_quota_timezone}</div></td>
                    <td>{role.default_rpm_limit === null ? <span className="unlimited-tag">ไม่จำกัด</span> : `${formatNumber(role.default_rpm_limit)} req/min`}</td>
                    <td><div className="model-chip-list">{role.model_names.length ? role.model_names.map((name) => <span className="model-chip" key={name}>{name}</span>) : <span className="muted-small">ไม่มีโมเดล</span>}</div></td>
                    <td><StatusBadge active={role.is_active} /></td>
                    <td>{new Intl.DateTimeFormat("th-TH", { dateStyle: "medium" }).format(new Date(role.created_at))}</td>
                    <td><button className="button button-danger button-small" title={`ลบ ${role.name}`} onClick={() => { setSelectedDelete(role); setSuccess(""); }}>ลบ</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {selectedDelete ? (
        <DeleteModal
          title="Delete Role"
          name={selectedDelete.name}
          detail="ลบได้เฉพาะ role ที่ไม่มี API key ผูกอยู่ รวมถึง key ที่ revoke แล้ว"
          onClose={() => setSelectedDelete(null)}
          onDelete={() => removeRole(selectedDelete)}
        />
      ) : null}
      {showCreate ? <CreateRoleModal models={models} onClose={() => setShowCreate(false)} onSubmit={createRole} /> : null}
    </>
  );
}

function CreateRoleModal({
  models,
  onClose,
  onSubmit,
}: {
  models: Model[];
  onClose: () => void;
  onSubmit: (payload: {
    name: string;
    display_name: string | null;
    default_quota_period: "daily" | "monthly";
    default_quota_timezone: string;
    default_quota_limit: number;
    default_rpm_limit: number | null;
    is_active: boolean;
    model_ids: number[];
  }) => Promise<string | null>;
}) {
  const [name, setName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [period, setPeriod] = useState<"daily" | "monthly">("monthly");
  const [timezone, setTimezone] = useState("Asia/Bangkok");
  const [quotaLimit, setQuotaLimit] = useState("100000");
  const [rpmLimit, setRpmLimit] = useState("");
  const [modelIds, setModelIds] = useState<number[]>([]);
  const [isActive, setIsActive] = useState(true);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  function toggleModel(id: number) {
    setModelIds((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    try {
      const error = await onSubmit({
        name: name.trim(),
        display_name: displayName.trim() || null,
        default_quota_period: period,
        default_quota_timezone: timezone.trim(),
        default_quota_limit: Number(quotaLimit),
        default_rpm_limit: rpmLimit ? Number(rpmLimit) : null,
        is_active: isActive,
        model_ids: modelIds,
      });
      setFormError(error ?? "");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title="Create Role" onClose={onClose}>
      <form className="modal-form" onSubmit={submit}>
        {formError ? <div className="form-error" role="alert">{formError}</div> : null}
        <div className="form-grid">
          <label className="field"><span>ชื่อ Role</span><input required maxLength={50} value={name} onChange={(event) => setName(event.target.value)} placeholder="เช่น student" /></label>
          <label className="field"><span>ชื่อที่แสดง</span><input maxLength={100} value={displayName} onChange={(event) => setDisplayName(event.target.value)} placeholder="เช่น นักศึกษา" /></label>
          <label className="field"><span>รอบโควตา</span><select value={period} onChange={(event) => setPeriod(event.target.value as "daily" | "monthly")}><option value="daily">รายวัน</option><option value="monthly">รายเดือน</option></select></label>
          <label className="field"><span>Timezone</span><input required maxLength={64} value={timezone} onChange={(event) => setTimezone(event.target.value)} placeholder="Asia/Bangkok" /></label>
          <label className="field"><span>โควตา (tokens)</span><input required type="number" min="1" value={quotaLimit} onChange={(event) => setQuotaLimit(event.target.value)} /></label>
          <label className="field"><span>RPM limit <small>(ว่าง = ไม่จำกัด)</small></span><input type="number" min="1" value={rpmLimit} onChange={(event) => setRpmLimit(event.target.value)} placeholder="ไม่จำกัด" /></label>
        </div>
        <fieldset className="model-picker">
          <legend>Models Available to This Role</legend>
          {models.length ? models.map((model) => (
            <label className="model-option" key={model.id}>
              <input type="checkbox" checked={modelIds.includes(model.id)} onChange={() => toggleModel(model.id)} />
              <span className="model-option-copy"><strong>{model.display_name || model.model_name}</strong><small>{model.model_name} · {model.provider_name}</small></span>
              {model.is_default ? <span className="default-label">Default</span> : null}
            </label>
          )) : <div className="muted-small">ยังไม่มีโมเดลในระบบ</div>}
        </fieldset>
        <label className="checkbox-row"><input type="checkbox" checked={isActive} onChange={(event) => setIsActive(event.target.checked)} /><span>เปิดใช้งาน Role</span></label>
        <div className="modal-actions"><button type="button" className="button button-secondary" onClick={onClose}>ยกเลิก</button><button className="button button-primary" disabled={saving}><Plus size={16} /> {saving ? "กำลังสร้าง..." : "สร้าง Role"}</button></div>
      </form>
    </Modal>
  );
}
