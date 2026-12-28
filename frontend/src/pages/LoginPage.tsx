import { useState, type FormEvent } from "react";
import { ArrowRight, Eye, EyeOff, LockKeyhole, Sparkles } from "lucide-react";
import { api } from "../api/client";
import { getErrorMessage } from "../components/ui";

export default function LoginPage({
  onLoggedIn,
}: {
  onLoggedIn: (token: string) => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      const response = await api.login(username.trim(), password);
      onLoggedIn(response.access_token);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-screen">
      <div className="login-decoration decoration-one" />
      <div className="login-decoration decoration-two" />
      <section className="login-card">
        <div className="login-brand">
          <div className="brand-mark"><span>AI</span></div>
          <span><b>AI Gateway</b></span>
        </div>
        <div className="login-icon"><LockKeyhole size={22} /></div>
        <div className="login-heading">
          <div className="eyebrow">ADMIN CONSOLE</div>
          <h1>Welcome back</h1>
          <p>ลงชื่อเข้าใช้เพื่อจัดการ AI Gateway ของคุณ</p>
        </div>
        {error ? <div className="form-error" role="alert">{error}</div> : null}
        <form onSubmit={submit} className="login-form">
          <label className="field">
            <span>Username</span>
            <input
              autoComplete="username"
              autoFocus
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="Enter your username"
              required
            />
          </label>
          <label className="field">
            <span>Password</span>
            <div className="password-input">
              <input
                autoComplete="current-password"
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="Enter your password"
                required
              />
              <button
                type="button"
                className="password-toggle"
                onClick={() => setShowPassword((value) => !value)}
                aria-label={showPassword ? "ซ่อนรหัสผ่าน" : "แสดงรหัสผ่าน"}
              >
                {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
              </button>
            </div>
          </label>
          <button className="button button-primary login-submit" disabled={busy}>
            {busy ? "กำลังเข้าสู่ระบบ..." : "Login"}
            {!busy ? <ArrowRight size={17} /> : null}
          </button>
        </form>
        <div className="login-secure">
          <Sparkles size={15} />
          <span>การเชื่อมต่อที่ปลอดภัยสำหรับผู้ดูแลระบบ</span>
        </div>
      </section>
      <div className="login-caption">จัดการผู้ให้บริการ โมเดล และการใช้งานในที่เดียว</div>
    </main>
  );
}
