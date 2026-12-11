import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, EyeOff, KeyRound, RefreshCw, UserPlus, Users as UsersIcon } from "lucide-react";
import { useState, type FormEvent } from "react";

import { useUser } from "../../auth";
import { Drawer } from "../../components/Drawer";
import { useToast } from "../../components/toast";
import { Alert, Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, PageLoader, Select } from "../../components/ui";
import { api, patch, post, put, type Account, type Role } from "../../lib/api";
import { dateTime } from "../../lib/format";

export const ROLE_INFO: Record<Role, { label: string; text: string }> = {
  maker: { label: "Maker", text: "Uploads files, runs reconciliations, decides items and submits them for approval." },
  checker: { label: "Checker", text: "Reviews submitted reconciliations and approves them or sends them back." },
  admin: { label: "Admin", text: "Everything a maker and a checker can do, plus rules and settings. Cannot manage users." },
  superadmin: { label: "Super admin", text: "Everything an admin can do, plus this Users page: adds people, sets roles and passwords." },
};
const MIN_PASSWORD = 10;
const crumbs = [{ label: "Admin" }, { label: "Users" }];

/** A temporary password the admin passes on; the person replaces it at first sign-in. */
function randomPassword(): string {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789";
  const bytes = crypto.getRandomValues(new Uint8Array(14));
  return Array.from(bytes, (b) => alphabet[b % alphabet.length]).join("");
}

function PasswordInput({ value, onChange, id }: { value: string; onChange: (v: string) => void; id: string }) {
  const [show, setShow] = useState(false);
  return (
    <div className="flex gap-2">
      <div className="relative flex-1">
        <Input id={id} type={show ? "text" : "password"} autoComplete="new-password" value={value} onChange={(e) => onChange(e.target.value)} className="pr-10" />
        <button type="button" onClick={() => setShow(!show)} className="absolute inset-y-0 right-0 px-3 text-slate-500 hover:text-slate-800"
          aria-label={show ? "Hide password" : "Show password"} title={show ? "Hide" : "Show"}>
          {show ? <EyeOff size={16} /> : <Eye size={16} />}
        </button>
      </div>
      <Button variant="secondary" onClick={() => { onChange(randomPassword()); setShow(true); }} title="Make a random 14-character password">
        <RefreshCw size={14} /> Generate
      </Button>
    </div>
  );
}

function RoleSelect({ value, onChange, disabled }: { value: Role; onChange: (r: Role) => void; disabled?: boolean }) {
  return (
    <>
      <Select value={value} onChange={(e) => onChange(e.target.value as Role)} disabled={disabled}>
        {(Object.keys(ROLE_INFO) as Role[]).map((r) => <option key={r} value={r}>{ROLE_INFO[r].label}</option>)}
      </Select>
      <p className="mt-1 text-xs text-slate-500">{ROLE_INFO[value].text}</p>
    </>
  );
}

function AddPerson({ onClose }: { onClose: () => void }) {
  const client = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({ display_name: "", username: "", role: "maker" as Role, password: "" });
  const add = useMutation({
    mutationFn: () => post<Account>("/api/users", form),
    onSuccess: (u) => {
      toast(`${u.display_name} added. Give them their username and temporary password.`);
      client.invalidateQueries({ queryKey: ["users"] });
      onClose();
    },
  });
  const ready = form.display_name.trim() && form.username.trim() && form.password.length >= MIN_PASSWORD;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (ready) add.mutate();
  };
  return (
    <Drawer title="Add a person" onClose={onClose}
      footer={<div className="flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button type="submit" form="add-person" disabled={!ready} loading={add.isPending}><UserPlus size={15} /> Add person</Button></div>}>
      <form id="add-person" onSubmit={submit} className="space-y-4">
        <Field label="Full name"><Input autoFocus value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} placeholder="Adya Thakur" /></Field>
        <Field label="Username" hint="What they type to sign in. An email address works; capitals do not matter.">
          <Input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} placeholder="adya.thakur@timesgroup.com" autoComplete="off" />
        </Field>
        <Field label="Role"><RoleSelect value={form.role} onChange={(role) => setForm({ ...form, role })} /></Field>
        <Field label="Temporary password" hint={`At least ${MIN_PASSWORD} characters. They must choose their own at their first sign-in.`}>
          <PasswordInput id="new-password" value={form.password} onChange={(password) => setForm({ ...form, password })} />
        </Field>
        {add.error && <Alert level="error">{add.error.message}</Alert>}
      </form>
    </Drawer>
  );
}

function ManagePerson({ person, onClose }: { person: Account; onClose: () => void }) {
  const me = useUser();
  const client = useQueryClient();
  const toast = useToast();
  const self = me.id === person.id;
  const [form, setForm] = useState({ display_name: person.display_name, username: person.username, role: person.role });
  const [password, setPassword] = useState("");
  const done = (message: string) => {
    toast(message);
    client.invalidateQueries({ queryKey: ["users"] });
    if (self) client.invalidateQueries({ queryKey: ["me"] });
  };
  const save = useMutation({
    mutationFn: () => patch<Account>(`/api/users/${person.id}`, form),
    onSuccess: () => { done("Changes saved"); onClose(); },
  });
  const reset = useMutation({
    mutationFn: () => put<Account>(`/api/users/${person.id}/password`, { password }),
    onSuccess: () => { done(`New temporary password set for ${person.display_name}`); setPassword(""); },
  });
  const toggle = useMutation({
    mutationFn: () => patch<Account>(`/api/users/${person.id}`, { active: !person.active }),
    onSuccess: (u) => { done(u.active ? `${u.display_name} can sign in again` : `${u.display_name} can no longer sign in`); onClose(); },
  });
  const changed = form.display_name !== person.display_name || form.username !== person.username || form.role !== person.role;

  return (
    <Drawer title={person.display_name} subtitle={person.username} onClose={onClose}>
      <Card>
        <CardHeader title="Details and role" />
        <form className="space-y-4 p-4" onSubmit={(e) => { e.preventDefault(); if (changed) save.mutate(); }}>
          <Field label="Full name"><Input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} /></Field>
          <Field label="Username"><Input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} autoComplete="off" /></Field>
          <Field label="Role">
            <RoleSelect value={form.role} onChange={(role) => setForm({ ...form, role })} disabled={self && person.role === "superadmin"} />
            {self && person.role === "superadmin" && <p className="mt-1 text-xs text-amber-700">You cannot remove your own super admin role; another super admin can.</p>}
          </Field>
          {save.error && <Alert level="error">{save.error.message}</Alert>}
          <div className="flex justify-end"><Button type="submit" disabled={!changed} loading={save.isPending}>Save changes</Button></div>
        </form>
      </Card>

      <Card>
        <CardHeader icon={<KeyRound size={16} />} title="Set a temporary password"
          description={self ? "To change your own password, use Change password under your name in the menu." :
            "For someone who forgot theirs. They must choose their own at their next sign-in."} />
        {!self && (
          <form className="space-y-3 p-4" onSubmit={(e) => { e.preventDefault(); if (password.length >= MIN_PASSWORD) reset.mutate(); }}>
            <PasswordInput id="reset-password" value={password} onChange={setPassword} />
            {reset.error && <Alert level="error">{reset.error.message}</Alert>}
            <div className="flex justify-end"><Button type="submit" variant="secondary" disabled={password.length < MIN_PASSWORD} loading={reset.isPending}>Set password</Button></div>
          </form>
        )}
      </Card>

      {!self && (
        <Card>
          <CardHeader title={person.active ? "Stop sign-in" : "Allow sign-in again"}
            description={person.active ? "For someone who left or no longer needs access. They are signed out at once; their history stays in the audit log." :
              "This person can sign in again with their existing password."} />
          <div className="space-y-3 p-4">
            {toggle.error && <Alert level="error">{toggle.error.message}</Alert>}
            <div className="flex justify-end">
              <Button variant={person.active ? "danger" : "success"} loading={toggle.isPending} onClick={() => toggle.mutate()}>
                {person.active ? "Disable account" : "Enable account"}
              </Button>
            </div>
          </div>
        </Card>
      )}
    </Drawer>
  );
}

export function UsersPage() {
  const me = useUser();
  const users = useQuery({ queryKey: ["users"], queryFn: () => api<Account[]>("/api/users") });
  const [adding, setAdding] = useState(false);
  const [managing, setManaging] = useState<number | null>(null);
  const person = users.data?.find((u) => u.id === managing);

  const header = (
    <PageHeader title="Users" crumbs={crumbs}
      description="Everyone who can sign in, and what they may do. One person, one login: the audit log names who prepared and who approved each reconciliation."
      actions={<Button onClick={() => setAdding(true)}><UserPlus size={15} /> Add person</Button>} />
  );
  if (!users.data)
    return <div className="space-y-5">{header}{users.error ? <Alert level="error">{users.error.message}</Alert> : <PageLoader />}</div>;

  return (
    <div className="space-y-5">
      {header}
      <Card>
        <CardHeader icon={<UsersIcon size={16} />} title="People" action={<Badge tone="neutral">{users.data.filter((u) => u.active).length} active</Badge>} />
        {users.data.length === 0 ? (
          <EmptyState title="No one yet" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-sm">
              <thead className="border-b border-slate-100 bg-slate-50/80 text-left text-xs font-medium text-slate-500">
                <tr>
                  <th className="px-4 py-2 font-medium">Name</th>
                  <th className="px-4 py-2 font-medium">Role</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Last sign-in</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody>
                {users.data.map((u) => (
                  <tr key={u.id} className={u.active ? "border-t border-slate-100" : "border-t border-slate-100 text-slate-400"}>
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-slate-900">{u.display_name}{u.id === me.id && <span className="ml-1.5 text-xs font-normal text-slate-500">(you)</span>}</div>
                      <div className="text-xs text-slate-500">{u.username}</div>
                    </td>
                    <td className="px-4 py-2.5"><Badge tone={u.role === "superadmin" ? "warn" : u.role === "admin" ? "info" : "neutral"}>{ROLE_INFO[u.role].label}</Badge></td>
                    <td className="px-4 py-2.5">
                      {!u.active ? <Badge tone="neutral">Disabled</Badge> : u.must_change_password ? <Badge tone="warn">Must set own password</Badge> : <Badge tone="good">Active</Badge>}
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{u.last_sign_in ? dateTime(u.last_sign_in) : "Never"}</td>
                    <td className="px-4 py-2.5 text-right"><Button size="sm" variant="secondary" onClick={() => setManaging(u.id)}>Manage</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {adding && <AddPerson onClose={() => setAdding(false)} />}
      {person && <ManagePerson key={person.id} person={person} onClose={() => setManaging(null)} />}
    </div>
  );
}
