import { useQueryClient } from "@tanstack/react-query";
import { Eye, EyeOff, Lock, ShieldCheck, Workflow } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { Alert, Button, Field, Input, usePageTitle } from "../components/ui";
import { post, type User } from "../lib/api";

const points = [
  { icon: Workflow, text: "Revenue and bank reconciliations with rule-based, auditable matching" },
  { icon: ShieldCheck, text: "Maker / checker sign-off with a full audit trail" },
  { icon: Lock, text: "Runs on ENIL's own servers; files never leave the network" },
];

export function Login() {
  usePageTitle("Sign in");
  const navigate = useNavigate();
  const location = useLocation();
  const client = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const user = await post<User>("/api/auth/login", { username: username.trim(), password });
      client.setQueryData(["me"], user);
      navigate((location.state as { from?: string } | null)?.from ?? "/", { replace: true });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_1.1fr]">
      <section className="relative hidden overflow-hidden bg-slate-900 p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-brand-600/30 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-32 -left-16 h-80 w-80 rounded-full bg-brand-800/30 blur-3xl" />
        <div className="relative">
          <img src="/brand/enil-logo-white.png" alt="ENIL · Entertainment Network (India) Ltd." className="h-16 w-auto" />
          <div className="mt-5 leading-tight">
            <div className="font-semibold">Finance Reco Hub</div>
            <div className="text-xs text-slate-400">Finance · internal</div>
          </div>
        </div>
        <div className="relative max-w-md">
          <h2 className="text-3xl font-semibold leading-tight tracking-tight">Month-end reconciliations, checked and signed off in one place.</h2>
          <ul className="mt-8 space-y-4">
            {points.map(({ icon: Icon, text }) => (
              <li key={text} className="flex items-start gap-3 text-sm text-slate-300">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/10">
                  <Icon size={16} className="text-brand-200" />
                </span>
                <span className="pt-1.5">{text}</span>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-slate-500">Entertainment Network India Ltd · for authorised Finance users only</p>
      </section>

      <section className="flex items-center justify-center px-4 py-12">
        <div className="w-full max-w-sm">
          <div className="mb-8 lg:hidden">
            <img src="/brand/enil-logo.png" alt="ENIL · Entertainment Network (India) Ltd." className="h-12 w-auto" />
            <div className="mt-4 leading-tight">
              <div className="font-semibold">Finance Reco Hub</div>
              <div className="text-xs text-slate-500">Finance · internal</div>
            </div>
          </div>
          <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
          <p className="mt-1 text-sm text-slate-500">Use your Finance Reco Hub account.</p>

          <form onSubmit={submit} className="mt-6 space-y-4">
            <Field label="Username">
              <Input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus required />
            </Field>
            <Field label="Password">
              <div className="relative">
                <Input
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  className="pr-10"
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute inset-y-0 right-0 flex items-center px-3 text-slate-400 hover:text-slate-700"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                >
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </Field>
            {error && <Alert level="error">{error}</Alert>}
            <Button type="submit" className="w-full py-2.5" loading={busy} disabled={!username || !password}>
              {busy ? "Signing in…" : "Sign in"}
            </Button>
          </form>
          <p className="mt-6 text-xs text-slate-500">Trouble signing in? Contact the Finance Reco Hub admin.</p>
        </div>
      </section>
    </div>
  );
}
