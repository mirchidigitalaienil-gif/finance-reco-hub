import { useMutation, useQueryClient } from "@tanstack/react-query";
import { KeyRound } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { useLogout, useUser } from "../auth";
import { useToast } from "../components/toast";
import { Alert, Button, Card, CardHeader, Field, Input, PageHeader } from "../components/ui";
import { put, type User } from "../lib/api";

const MIN_PASSWORD = 10;

/** Everyone changes their own password here; someone whose password an admin set is sent here first. */
export function ChangePassword() {
  const user = useUser();
  const forced = Boolean(user.must_change_password);
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const logout = useLogout();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const change = useMutation({
    mutationFn: () => put<User>("/api/auth/password", { current_password: current, new_password: next }),
    onSuccess: (me) => {
      client.setQueryData(["me"], me);
      toast("Password changed");
      navigate("/", { replace: true });
    },
  });
  const mismatch = again.length > 0 && again !== next;
  const ready = current && next.length >= MIN_PASSWORD && next === again;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready) change.mutate();
  };

  return (
    <div className="max-w-xl space-y-5">
      <PageHeader title={forced ? "Choose your own password" : "Change password"}
        description={forced ? "An admin set a temporary password for you. Choose your own to continue; only you will know it." : undefined} />
      <Card>
        <CardHeader icon={<KeyRound size={16} />} title={`Signed in as ${user.username}`} />
        <form className="space-y-4 p-4" onSubmit={submit}>
          <Field label={forced ? "Temporary password" : "Current password"}>
            <Input type="password" autoComplete="current-password" autoFocus value={current} onChange={(e) => setCurrent(e.target.value)} />
          </Field>
          <Field label="New password" hint={`At least ${MIN_PASSWORD} characters. A short sentence is easy to remember and hard to guess.`}>
            <Input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
          </Field>
          <Field label="New password again">
            <Input type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} />
            {mismatch && <p className="mt-1 text-xs text-red-700">The two new passwords differ.</p>}
          </Field>
          {change.error && <Alert level="error">{change.error.message}</Alert>}
          <div className="flex justify-end gap-2">
            {forced ? <Button variant="ghost" onClick={logout}>Sign out</Button> : <Button variant="ghost" onClick={() => navigate(-1)}>Cancel</Button>}
            <Button type="submit" disabled={!ready} loading={change.isPending}>Save new password</Button>
          </div>
        </form>
      </Card>
    </div>
  );
}
