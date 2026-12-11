import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, Replace, Trash2 } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { can, useUser } from "../../auth";
import { DropZone } from "../../components/DropZone";
import { useToast } from "../../components/toast";
import { Alert, Button, Card } from "../../components/ui";
import { ApiError, post, type Upload } from "../../lib/api";
import { periodName, type BankRun, type WeekMismatches } from "../../lib/bank";
import { MismatchPanel } from "./BankNew";

type Side = "sap" | "bank";
const LABEL: Record<Side, string> = { sap: "SAP bank GL file", bank: "Bank statement" };

/** The week's two files: each can be replaced or deleted on its own (latest draft week, makers). */
export function RunFiles({ run }: { run: BankRun }) {
  const user = useUser();
  const editable = run.weekly && run.state === "draft" && can(user, "maker");
  const [editing, setEditing] = useState<Side | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<Side | null>(null);
  const [pending, setPending] = useState<{ side: Side; upload: number | null } | null>(null);
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();

  const change = useMutation({
    mutationFn: (v: { side: Side; upload: number | null; resetFrom?: string }) =>
      post<BankRun>(`/api/bank/runs/${run.id}/files`, { side: v.side, upload_id: v.upload, reset_from: v.resetFrom ?? null }),
    onMutate: (v) => setPending({ side: v.side, upload: v.upload }),
    onSuccess: (r, v) => {
      client.invalidateQueries({ queryKey: ["bank-runs"] });
      client.invalidateQueries({ queryKey: ["bank-register"] });
      toast(`${LABEL[v.side]} ${v.upload === null ? "deleted" : "replaced"} · ${periodName(r)} re-matched; unchanged lines kept their matches and decisions`);
      setEditing(null);
      setConfirmDelete(null);
      setPending(null);
      navigate(`/bank/runs/${r.id}`);
    },
  });
  const mismatch =
    change.error instanceof ApiError && change.error.status === 409 && Array.isArray(change.error.detail?.mismatches)
      ? (change.error.detail as unknown as WeekMismatches)
      : null;

  const file = (side: Side) => {
    const u = run.uploads?.[side];
    return (
      <div className="flex min-w-0 flex-1 flex-col gap-2 rounded-lg border border-slate-200 p-3">
        <div className="text-xs font-medium text-slate-500">{LABEL[side]}</div>
        <div className="flex min-w-0 items-center gap-2 text-sm">
          <FileSpreadsheet size={16} className="shrink-0 text-slate-400" />
          {u ? <span className="truncate" title={u.file_name}>{u.file_name}</span> : <span className="text-slate-500">No file (deleted)</span>}
          {u && run.files > 1 && <span className="shrink-0 text-xs text-slate-500">+ earlier files</span>}
        </div>
        {editable && editing !== side && confirmDelete !== side && (
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => { change.reset(); setConfirmDelete(null); setEditing(side); }}><Replace size={14} /> {u ? "Replace" : "Upload"}</Button>
            {u && <Button size="sm" variant="ghost" onClick={() => { change.reset(); setEditing(null); setConfirmDelete(side); }}><Trash2 size={14} /> Delete</Button>}
          </div>
        )}
        {confirmDelete === side && (
          <div className="space-y-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
            <p>Delete the {LABEL[side].toLowerCase()}? This week is matched again without it. The other file and earlier weeks stay as they are.</p>
            <div className="flex gap-2">
              <Button size="sm" loading={change.isPending} onClick={() => change.mutate({ side, upload: null })}>Delete file</Button>
              <Button size="sm" variant="secondary" onClick={() => setConfirmDelete(null)}>Cancel</Button>
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <Card className="space-y-3 p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">Files</h2>
        {editable && <span className="text-xs text-slate-500">Replace or delete either file. Unchanged lines keep their matches and decisions.</span>}
      </div>
      <div className="flex flex-col gap-3 sm:flex-row">
        {file("sap")}
        {file("bank")}
      </div>
      {editing && (
        <div className="space-y-2">
          <DropZone step={1} source={editing === "sap" ? "sap_gl" : "bank_statement"} title={`New ${LABEL[editing].toLowerCase()}`}
            hint="It replaces this week's file; the other file is kept" upload={null} amountLabel="Net movement" showDuration={false}
            onUploaded={(u: Upload | null) => u?.ok && change.mutate({ side: editing, upload: u.id })} />
          <Button size="sm" variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
        </div>
      )}
      {mismatch && pending ? (
        <MismatchPanel detail={mismatch} busy={change.isPending} onReset={() => change.mutate({ ...pending, resetFrom: mismatch.reset_from })} />
      ) : (
        change.error && <Alert level="error">{change.error.message}</Alert>
      )}
    </Card>
  );
}
