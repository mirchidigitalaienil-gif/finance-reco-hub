import { useMutation } from "@tanstack/react-query";
import { Check, CheckCircle2, Lock, Send, Undo2 } from "lucide-react";
import { useState } from "react";

import { can, useUser } from "../auth";
import type { RunState } from "../lib/api";
import { post } from "../lib/api";
import { dateTime } from "../lib/format";
import { useToast } from "./toast";
import { Alert, Button, Card, Checklist, Textarea, cn, type CheckItem } from "./ui";

type Signed = {
  id: number;
  state: RunState;
  created_by: string;
  created_at: string;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
};

function Stepper({ run }: { run: Signed }) {
  const steps = [
    { label: "Prepared", who: run.created_by, at: run.created_at, done: true },
    { label: "Submitted", who: run.submitted_by, at: run.submitted_at, done: run.state !== "draft" },
    { label: "Approved", who: run.approved_by, at: run.approved_at, done: run.state === "approved" },
  ];
  const current = steps.findIndex((s) => !s.done);
  return (
    <ol className="grid grid-cols-3 gap-2">
      {steps.map((s, i) => (
        <li key={s.label} className="relative">
          {i > 0 && (
            <span aria-hidden className={cn("absolute -left-1/2 right-1/2 top-3.5 h-0.5", s.done ? "bg-emerald-400" : "bg-slate-200")} />
          )}
          <div className="relative flex flex-col items-center text-center">
            <span
              className={cn(
                "flex h-7 w-7 items-center justify-center rounded-full text-xs font-semibold ring-4 ring-white",
                s.done ? "bg-emerald-500 text-white" : i === current ? "bg-white text-brand-700 ring-brand-100 outline-2 outline-brand-600" : "bg-slate-100 text-slate-400",
              )}
            >
              {s.done ? <Check size={14} strokeWidth={3} /> : i + 1}
            </span>
            <span className={cn("mt-1.5 text-xs font-medium", s.done || i === current ? "text-slate-900" : "text-slate-400")}>{s.label}</span>
            {s.done && s.who ? (
              <span className="mt-0.5 text-[11px] leading-tight text-slate-500">
                {s.who.replace(/\s*\(.*\)$/, "")}
                <br />
                {dateTime(s.at)}
              </span>
            ) : i === current ? (
              <span className="mt-0.5 text-[11px] leading-tight text-brand-700">{i === 1 ? "Maker reviews and submits" : "Checker approves"}</span>
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  );
}

/**
 * Maker/checker workflow for one run: where it stands, what must be done before submitting,
 * and the submit / approve / send-back actions for whoever holds it now.
 */
export function SignOff<T extends Signed>({ run, apiBase, checks, onChanged }: {
  run: T;
  /** e.g. "/api/revenue/runs/3" */
  apiBase: string;
  /** Conditions the API enforces before a draft can be submitted. */
  checks: CheckItem[];
  onChanged: (run: T) => void;
}) {
  const user = useUser();
  const toast = useToast();
  const [comment, setComment] = useState("");
  const act = useMutation({
    mutationFn: (action: "submit" | "approve" | "send-back") => post<T>(`${apiBase}/${action}`, { comment: comment.trim() }),
    onSuccess: (r, action) => {
      onChanged(r);
      setComment("");
      toast({ submit: "Submitted for approval", approve: "Run approved and locked", "send-back": "Sent back to the maker" }[action]);
    },
  });

  const isMaker = can(user, "maker") && run.state === "draft";
  const isChecker = can(user, "checker") && run.state === "submitted";
  const ownRun = [run.created_by, run.submitted_by].includes(user.display_name);
  const blocking = checks.filter((c) => !c.ok);

  let body;
  if (run.state === "approved") {
    body = (
      <div className="flex items-start gap-2 text-sm text-slate-600">
        <Lock size={16} className="mt-0.5 shrink-0 text-emerald-600" />
        <span>
          Approved by <b className="font-medium text-slate-900">{run.approved_by}</b> on {dateTime(run.approved_at)}. The run is locked; reviews can no longer change.
        </span>
      </div>
    );
  } else if (isMaker) {
    body = (
      <div className="space-y-3">
        <div className="text-sm font-medium text-slate-700">{blocking.length ? `Before submitting (${blocking.length} to go)` : "Ready to submit"}</div>
        <Checklist items={checks} />
        <Textarea value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Note for the checker (optional)" className="min-h-16" />
        <Button className="w-full" onClick={() => act.mutate("submit")} disabled={blocking.length > 0} loading={act.isPending && act.variables === "submit"}>
          <Send size={16} /> Submit for approval
        </Button>
      </div>
    );
  } else if (isChecker) {
    body = (
      <div className="space-y-3">
        <p className="text-sm text-slate-600">
          Submitted by <b className="font-medium text-slate-900">{run.submitted_by}</b> on {dateTime(run.submitted_at)}. Check the review decisions, then approve or send it back.
        </p>
        {ownRun && <Alert level="info">You prepared this run, so a different checker must approve it.</Alert>}
        <Textarea
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          placeholder="Comment (required to send back)"
          className="min-h-16"
        />
        <div className="grid grid-cols-2 gap-2">
          <Button variant="danger" onClick={() => act.mutate("send-back")} disabled={!comment.trim() || act.isPending} title={!comment.trim() ? "Say why the run is sent back" : undefined}>
            <Undo2 size={16} /> Send back
          </Button>
          <Button variant="success" onClick={() => act.mutate("approve")} disabled={ownRun || act.isPending} loading={act.isPending && act.variables === "approve"}>
            <CheckCircle2 size={16} /> Approve
          </Button>
        </div>
      </div>
    );
  } else {
    body = (
      <p className="text-sm text-slate-600">
        {run.state === "draft" ? "A maker is preparing this run. You can follow the reviews; nothing is waiting on you yet." : `Waiting for a checker to approve. Submitted by ${run.submitted_by}.`}
      </p>
    );
  }

  return (
    <Card>
      <div className="border-b border-slate-200 px-4 py-4">
        <Stepper run={run} />
      </div>
      <div className="space-y-3 p-4">
        {body}
        {act.error && <Alert level="error">{act.error.message}</Alert>}
      </div>
    </Card>
  );
}
