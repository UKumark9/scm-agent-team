import { useEffect, useState } from "react";
import { api } from "./api.js";

const MIN_PASSWORD = 10; // the same as in accounts.py, which has the final say

export default function AuthPage({ notice, onSignedIn }) {
  const [registering, setRegistering] = useState(false);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const title = registering ? "Create your account" : "Sign in";
  useEffect(() => {
    document.title = `${title} - Supply chain team`;
  }, [title]);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const { user } = registering
        ? await api("register", "POST", { name, email, password })
        : await api("session", "POST", { email, password });
      onSignedIn(user);
    } catch (failure) {
      setError(failure.message);
      setBusy(false);
    }
  }

  function switchMode() {
    setRegistering(!registering);
    setPassword("");
    setError("");
  }

  return (
    <div className="auth">
      <section className="auth-about">
        <p className="brand"><img src="/icon.svg" alt="" /> Supply chain team</p>
        <div>
          <h1>Ask about deliveries, sales and policies.</h1>
          <p>A team of AI agents works out the answer from the store's own data, and asks
            you before it saves an escalation.</p>
        </div>
      </section>

      <main className="auth-main">
        <form onSubmit={submit} aria-labelledby="auth-title">
          <h2 id="auth-title">{title}</h2>
          {notice && !registering && !error && <p className="auth-notice" role="status">{notice}</p>}
          {registering && (
            <label>
              Name
              <input key="name" value={name} onChange={(e) => setName(e.target.value)}
                autoComplete="name" maxLength={80} required autoFocus />
            </label>
          )}
          <label>
            Email
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)}
              autoComplete="username" maxLength={254} required autoFocus />
          </label>
          <div className="field">
            <label htmlFor="password">Password</label>
            <div className="password">
              <input id="password" type={visible ? "text" : "password"} value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete={registering ? "new-password" : "current-password"}
                minLength={registering ? MIN_PASSWORD : undefined} maxLength={128} required
                aria-describedby={registering ? "password-hint" : undefined} />
              <button type="button" onClick={() => setVisible(!visible)}
                aria-label={visible ? "Hide password" : "Show password"}>
                {visible ? "Hide" : "Show"}
              </button>
            </div>
            {registering && <small id="password-hint">At least {MIN_PASSWORD} characters</small>}
          </div>
          {error && <p className="auth-error" role="alert">{error}</p>}
          <button className="primary" disabled={busy}>
            {registering ? "Create account" : "Sign in"}
          </button>
          <p className="auth-switch">
            {registering ? "Already have an account?" : "New here?"}{" "}
            <button type="button" className="link" onClick={switchMode}>
              {registering ? "Sign in" : "Create an account"}
            </button>
          </p>
        </form>
      </main>
    </div>
  );
}
