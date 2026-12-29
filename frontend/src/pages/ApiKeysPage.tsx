import { useEffect, useState, type FormEvent } from "react";
import { Check, Copy, KeyRound, Plus, ShieldAlert } from "lucide-react";
import { api } from "../api/client";
import { EmptyState, formatDate, formatNumber, getErrorMessage, LoadingState, Modal, Notice, PageHeader, StatusBadge } from "../components/ui";
import type { ApiKey, ApiKeyCreated, Role } from "../types";

export default function ApiKeysPage() {
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [createdKey, setCreatedKey] = useState<ApiKeyCreated | null>(null);
  const [selectedRevoke, setSelectedRevoke] = useState<ApiKey | null>(null);
  const [revoking, setRevoking] = useState(false);
  const [revokeError, setRevokeError] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function load() {
    setLoading(true);
    setError("");
    try {
      const [keyRows, roleRows] = await Promise.all([api.apiKeys(), api.roles()]);
      setKeys(keyRows);
      setRoles(roleRows);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, []);

  async function createKey(payload: Parameters<typeof api.createApiKey>[0]): Promise<string | null> {
    setSuccess("");
    try {
      const created = await api.createApiKey(payload);
      setCreatedKey(created);
      setShowCreate(false);
      setSuccess("สร้าง Virtual key แล้ว คัดลอก key เก็บไว้ก่อนปิดหน้าต่างนี้");
      await load();
      return null;
    } catch (err) {
      return getErrorMessage(err);
    }
  }

  async function confirmRevoke() {
    if (!selectedRevoke) return;
    setRevoking(true);
    setRevokeError("");
    try {
      await api.revokeApiKey(selectedRevoke.id);
      setSelectedRevoke(null);
      setSuccess(`Revoke key ${selectedRevoke.key_prefix} เรียบร้อยแล้ว`);
      await load();
    } catch (err) {
      setRevokeError(getErrorMessage(err));
    } finally {
      setRevoking(false);
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="CREDENTIALS"
        title="API Keys"
        description="ออก key ให้ผู้ใช้งาน กำหนด role, quota และวันหมดอายุ"
        action={<button className="button button-primary" onClick={() => setShowCreate(true)} disabled={!roles.length}><Plus size={17} /> เพิ่ม API key</button>}
      />
      {error ? <Notice onDismiss={() => setError("")}>{error}</Notice> : null}
      {success ? <Notice tone="success" onDismiss={() => setSuccess("")}>{success}</Notice> : null}
      <div className="key-security-note"><ShieldAlert size={17} /><span><strong>Keep your key secure</strong> — ระบบจะแสดง key เต็มเพียงครั้งเดียวหลังสร้าง และไม่สามารถเรียกดูซ้ำได้</span></div>
      <section className="panel table-panel">
        <div className="panel-heading"><div><h2>Virtual Keys</h2><p>{keys.length} keys ทั้งหมด</p></div><span className="result-count"><KeyRound size={14} /> {keys.filter((key) => key.is_active && !key.revoked_at).length} active</span></div>
        {loading ? <LoadingState /> : keys.length === 0 ? <EmptyState title="No API keys yet" description="สร้าง key แล้วผูกกับ Role เพื่อให้ client เรียก Gateway ได้" /> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Owner</th><th>Key Prefix</th><th>Role</th><th>Quota</th><th>RPM</th><th>Expires</th><th>Last Used</th><th>Status</th><th /></tr></thead>
              <tbody>
                {keys.map((key) => (
                  <tr key={key.id}>
                    <td><div className="primary-cell"><strong>{key.owner_label}</strong><small>สร้าง {formatDate(key.created_at)}</small></div></td>
                    <td><code className="key-prefix">{key.key_prefix}••••••••</code></td>
                    <td><span className="role-tag">{key.role_name}</span></td>
                    <td><strong>{formatNumber(key.quota_used)}</strong><span className="muted-small"> / {formatNumber(key.quota_limit)}</span><div className="quota-progress"><span style={{ width: `${Math.min(100, (key.quota_used / key.quota_limit) * 100)}%` }} /></div></td>
                    <td>{key.rpm_limit === null ? "ตาม Role" : `${formatNumber(key.rpm_limit)}/min`}</td>
                    <td>{key.expires_at ? formatDate(key.expires_at) : "ไม่หมดอายุ"}</td>
                    <td>{formatDate(key.last_used_at)}</td>
                    <td><StatusBadge active={key.is_active && !key.revoked_at} activeLabel="Active" inactiveLabel={key.revoked_at ? "Revoked" : "Inactive"} /></td>
                    <td>{key.is_active && !key.revoked_at ? <button className="button button-danger button-small" title={`Revoke ${key.owner_label}`} onClick={() => {
                      setSelectedRevoke(key);
                      setRevokeError("");
                      setError("");
                      setSuccess("");
                    }}>Revoke</button> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {showCreate ? <CreateKeyModal roles={roles} onClose={() => setShowCreate(false)} onSubmit={createKey} /> : null}
      {createdKey ? <CreatedKeyModal apiKey={createdKey} onClose={() => setCreatedKey(null)} /> : null}
      {selectedRevoke ? (
        <RevokeKeyModal
          apiKey={selectedRevoke}
          error={revokeError}
          loading={revoking}
          onClose={() => {
            if (!revoking) setSelectedRevoke(null);
          }}
          onConfirm={() => void confirmRevoke()}
        />
      ) : null}
    </>
  );
}

function RevokeKeyModal({
  apiKey,
  error,
  loading,
  onClose,
  onConfirm,
}: {
  apiKey: ApiKey;
  error: string;
  loading: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  return (
    <Modal title="Revoke API Key" onClose={onClose}>
      <div className="created-key-content">
        <div className="key-security-note">
          <ShieldAlert size={17} />
          <span><strong>การดำเนินการนี้ย้อนกลับไม่ได้</strong> — key นี้จะไม่สามารถใช้เรียก Gateway ได้อีก</span>
        </div>
        <h3>{apiKey.owner_label}</h3>
        <div className="created-key-meta">Key prefix: {apiKey.key_prefix}</div>
        {error ? <div className="form-error" role="alert">{error}</div> : null}
        <div className="modal-actions">
          <button className="button button-secondary" onClick={onClose} disabled={loading}>ยกเลิก</button>
          <button className="button button-danger" onClick={onConfirm} disabled={loading}>
            {loading ? "กำลัง Revoke..." : "ยืนยัน Revoke"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

function CreateKeyModal({
  roles,
  onClose,
  onSubmit,
}: {
  roles: Role[];
  onClose: () => void;
  onSubmit: (payload: Parameters<typeof api.createApiKey>[0]) => Promise<string | null>;
}) {
  const [owner, setOwner] = useState("");
  const [roleId, setRoleId] = useState(roles[0]?.id.toString() ?? "");
  const [quotaPeriod, setQuotaPeriod] = useState("");
  const [quotaTimezone, setQuotaTimezone] = useState("");
  const [quotaLimit, setQuotaLimit] = useState("");
  const [rpmLimit, setRpmLimit] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    try {
      const error = await onSubmit({
        owner_label: owner.trim(),
        role_id: Number(roleId),
        quota_period: quotaPeriod ? quotaPeriod as "daily" | "monthly" : null,
        quota_timezone: quotaTimezone.trim() || null,
        quota_limit: quotaLimit ? Number(quotaLimit) : null,
        rpm_limit: rpmLimit ? Number(rpmLimit) : null,
        expires_at: expiresAt ? new Date(expiresAt).toISOString() : null,
      });
      setFormError(error ?? "");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title="Create API Key" onClose={onClose}>
      <form className="modal-form" onSubmit={submit}>
        {formError ? <div className="form-error" role="alert">{formError}</div> : null}
        <div className="form-grid">
          <label className="field"><span>ชื่อเจ้าของ key</span><input required maxLength={150} value={owner} onChange={(event) => setOwner(event.target.value)} placeholder="เช่น ทีมวิจัย" /></label>
          <label className="field"><span>Role</span><select required value={roleId} onChange={(event) => setRoleId(event.target.value)}>{roles.map((role) => <option key={role.id} value={role.id}>{role.display_name} · {role.name}</option>)}</select></label>
          <label className="field"><span>รอบ quota <small>(ว่าง = ตาม Role)</small></span><select value={quotaPeriod} onChange={(event) => setQuotaPeriod(event.target.value)}><option value="">ตาม Role</option><option value="daily">รายวัน</option><option value="monthly">รายเดือน</option></select></label>
          <label className="field"><span>Timezone <small>(ว่าง = ตาม Role)</small></span><input maxLength={64} value={quotaTimezone} onChange={(event) => setQuotaTimezone(event.target.value)} placeholder="Asia/Bangkok" /></label>
          <label className="field"><span>Quota limit <small>(ว่าง = ตาม Role)</small></span><input type="number" min="1" value={quotaLimit} onChange={(event) => setQuotaLimit(event.target.value)} placeholder="ใช้ค่า Role" /></label>
          <label className="field"><span>RPM limit <small>(ว่าง = ตาม Role)</small></span><input type="number" min="1" value={rpmLimit} onChange={(event) => setRpmLimit(event.target.value)} placeholder="ใช้ค่า Role" /></label>
          <label className="field field-full"><span>วันหมดอายุ <small>(ไม่กำหนด = ไม่หมดอายุ)</small></span><input type="datetime-local" value={expiresAt} onChange={(event) => setExpiresAt(event.target.value)} /></label>
        </div>
        <div className="inline-hint">Quota/RPM ที่เว้นว่างจะใช้ค่าเริ่มต้นจาก Role ที่เลือก</div>
        <div className="modal-actions"><button type="button" className="button button-secondary" onClick={onClose}>ยกเลิก</button><button className="button button-primary" disabled={saving}><KeyRound size={16} /> {saving ? "กำลังสร้าง..." : "สร้าง key"}</button></div>
      </form>
    </Modal>
  );
}

function CreatedKeyModal({ apiKey, onClose }: { apiKey: ApiKeyCreated; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState("");

  async function copyKey() {
    setCopyError("");
    try {
      await navigator.clipboard.writeText(apiKey.api_key);
      setCopied(true);
    } catch {
      setCopyError("คัดลอกอัตโนมัติไม่ได้ กรุณาเลือกและคัดลอก key ด้วยตนเอง");
    }
  }

  return (
    <Modal title="API Key Created" onClose={onClose}>
      <div className="created-key-content">
        <div className="created-key-icon"><Check size={22} /></div>
        <h3>Save your API key</h3>
        <p>ระบบจะแสดง key เต็มครั้งนี้เท่านั้น หากปิดหน้าต่างจะไม่สามารถเรียกดู key นี้ซ้ำได้</p>
        <div className="secret-key-box"><code>{apiKey.api_key}</code><button className="button button-secondary button-small" onClick={() => void copyKey()}><Copy size={15} /> {copied ? "คัดลอกแล้ว" : "คัดลอก"}</button></div>
        {copyError ? <div className="form-error">{copyError}</div> : null}
        <div className="created-key-meta">{apiKey.owner_label} · Role {apiKey.role_name} · Prefix {apiKey.key_prefix}</div>
        <div className="modal-actions"><button className="button button-primary" onClick={onClose}>บันทึก key แล้ว</button></div>
      </div>
    </Modal>
  );
}
