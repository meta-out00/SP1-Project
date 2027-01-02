import { useState } from "react";
import { ShieldAlert } from "lucide-react";
import { getErrorMessage, Modal } from "./ui";

export default function DeleteModal({
  title,
  name,
  detail,
  onClose,
  onDelete,
}: {
  title: string;
  name: string;
  detail: string;
  onClose: () => void;
  onDelete: () => Promise<void>;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");

  async function confirm() {
    setDeleting(true);
    setError("");
    try {
      await onDelete();
    } catch (err) {
      setError(getErrorMessage(err));
      setDeleting(false);
    }
  }

  return (
    <Modal title={title} onClose={() => { if (!deleting) onClose(); }}>
      <div className="created-key-content">
        <div className="key-security-note">
          <ShieldAlert size={17} />
          <span><strong>การลบย้อนกลับไม่ได้</strong> — {detail}</span>
        </div>
        <h3>{name}</h3>
        {error ? <div className="form-error" role="alert">{error}</div> : null}
        <div className="modal-actions">
          <button className="button button-secondary" onClick={onClose} disabled={deleting}>ยกเลิก</button>
          <button className="button button-danger" onClick={() => void confirm()} disabled={deleting}>
            {deleting ? "กำลังลบ..." : "ยืนยันการลบ"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
