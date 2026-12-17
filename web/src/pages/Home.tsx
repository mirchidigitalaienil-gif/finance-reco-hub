import { useQueries, useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, ArrowRight, Banknote, CalendarCheck, CheckCircle2, Clock3, FileBarChart2, FileStack, History, ListChecks, Plus, Scale, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { can, useUser } from "../auth";
import { Alert, Card, CardHeader, EmptyState, LinkButton, PageHeader, PageLoader, StateBadge, cn } from "../components/ui";
import { api, type Run, type RunListItem } from "../lib/api";
import { monthName, type BankRun, type BankRunListItem } from "../lib/bank";
import { monthLabel, number } from "../lib/format";
import { shortMonth, type CloseListItem } from "../lib/close";
import { fetchRuns, modeLabel } from "../lib/cmsReco";
import type { Stage2RunListItem } from "../lib/stage2";
import type { Stage3RunListItem } from "../lib/stage3";

type Task = { key: string; icon: LucideIcon; module: string; title: string; detail: string; tone: "todo" | "wait" | "done"; href: string; action: string };

const toneStyle = {
  todo: { icon: ListChecks, cls: "bg-amber-100 text-amber-700" },
  wait: { icon: Clock3, cls: "bg-sky-100 text-sky-700" },
  done: { icon: CheckCircle2, cls: "bg-emerald-100 text-emerald-700" },
};

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

/** What each open run needs next, from the point of view of the person looking. */
function tasksFor(user: ReturnType<typeof useUser>, revenue: Run[], bank: BankRun[], stage2: Stage2RunListItem[] = [],
  allRevenue: RunListItem[] = [], stage3: Stage3RunListItem[] = [], closes: CloseListItem[] = []): Task[] {
  const tasks: Task[] = [];
  const maker = can(user, "maker");
  const checker = can(user, "checker");
  // A month with a revenue close is one task; its stage runs are not listed on their own.
  const inClose = new Set(closes.map((c) => c.month));
  for (const c of closes) {
    if (c.state === "approved") continue;
    const base = { key: `close-${c.month}`, icon: CalendarCheck, module: "Revenue close", title: `${shortMonth(c.month)} · stages 1–3`, href: `/revenue/close/${c.month}` };
    if (c.state === "submitted") {
      tasks.push(checker ? { ...base, tone: "todo", detail: `Submitted by ${c.submitted_by} · approve the month (all three stages)`, action: "Approve" }
        : { ...base, tone: "wait", detail: "Waiting for the checker", action: "Open" });
      continue;
    }
    if (!maker) continue;
    const broken = c.stages.find((s) => s.status === "failed" || s.status === "stale");
    const waiting = c.stages.flatMap((s) => (s.status === "waiting" ? s.waiting_for : [])).filter((w) => !w.startsWith("stage "));
    if (c.pending)
      tasks.push({ ...base, tone: "todo", action: "Review",
        detail: `${number(c.pending)} decision${c.pending === 1 ? "" : "s"} to make (${c.stages.filter((s) => s.run?.pending).map((s) => `stage ${s.stage}: ${s.run!.pending}`).join(" · ")})` });
    else if (broken)
      tasks.push({ ...base, tone: "todo", action: "Open", detail: `Stage ${broken.stage} ${broken.status === "failed" ? "could not run" : "is out of date"}` });
    else if (waiting.length)
      tasks.push({ ...base, tone: "wait", action: "Open", detail: `Waiting for: ${waiting.join(", ")}` });
    else
      tasks.push({ ...base, tone: "done", action: "Submit", detail: "Every stage built and decided · ready to submit the month" });
  }
  for (const r of revenue) {
    if (inClose.has(r.month)) continue;
    const base = { key: `rev-${r.id}`, icon: FileBarChart2, module: "Revenue reco", title: monthLabel(r.month), href: `/runs/${r.id}` };
    if (r.state === "draft" && maker)
      tasks.push(r.pending_decisions
        ? { ...base, tone: "todo", detail: `${number(r.pending_decisions)} difference${r.pending_decisions === 1 ? "" : "s"} to decide`, action: "Review" }
        : { ...base, tone: "done", detail: "Every difference decided · ready to submit", action: "Submit" });
    else if (r.state === "submitted")
      tasks.push(checker ? { ...base, tone: "todo", detail: `Submitted by ${r.submitted_by} · awaiting your approval`, action: "Approve" }
        : { ...base, tone: "wait", detail: "Waiting for the checker", action: "Open" });
  }
  // Items brought forward from earlier months show up in every later month: ask for them once per account.
  const earlier = new Map<string, BankRun>();
  for (const r of bank) {
    const latest = earlier.get(r.account);
    if (!latest || r.month > latest.month) earlier.set(r.account, r);
  }
  for (const r of earlier.values()) {
    const undecided = r.reviews.missing.filter((t) => t.startsWith("item:")).length;
    if (undecided && r.state === "draft" && maker)
      tasks.push({ key: `register-${r.account}`, icon: History, module: "Bank reco", title: `${r.account} · open items register`, tone: "todo",
        detail: `${number(undecided)} earlier item${undecided === 1 ? "" : "s"} still need a decision (once, kept every month)`,
        href: `/bank/register?account=${encodeURIComponent(r.account)}`, action: "Review" });
  }
  for (const r of bank) {
    const pending = r.reviews.missing.filter((t) => !t.startsWith("item:")).length;
    const base = { key: `bank-${r.id}`, icon: Banknote, module: "Bank reco", title: `${r.account} · ${monthName(r.month)}`, href: `/bank/runs/${r.id}` };
    if (r.state === "draft" && maker)
      tasks.push(pending
        ? { ...base, tone: "todo", detail: `${number(pending)} item${pending === 1 ? "" : "s"} to decide`, action: "Review" }
        : r.reviews.missing.length
          ? { ...base, tone: "todo", detail: "This month's items are decided · earlier items in the register still need a decision", action: "Open" }
          : r.sap_opening_paise === null
          ? { ...base, tone: "todo", detail: "Enter the SAP opening balance", action: "Open" }
          : { ...base, tone: "done", detail: "Every item decided · BRS ready to submit", action: "Submit" });
    else if (r.state === "submitted")
      tasks.push(checker ? { ...base, tone: "todo", detail: `Submitted by ${r.submitted_by} · awaiting your approval`, action: "Approve" }
        : { ...base, tone: "wait", detail: "Waiting for the checker", action: "Open" });
  }
  for (const r of stage2) {
    if (inClose.has(r.month)) continue;
    const base = { key: `s2-${r.id}`, icon: Scale, module: "Revenue reco · stage 2", title: `${monthLabel(r.month)} · EMSIS vs SAP`, href: `/revenue/stage2/runs/${r.id}` };
    if (r.state === "draft" && maker)
      tasks.push(r.pending_decisions
        ? { ...base, tone: "todo", detail: `${number(r.pending_decisions)} item${r.pending_decisions === 1 ? "" : "s"} to decide`, action: "Review" }
        : { ...base, tone: "done", detail: "Every item decided · ready to submit", action: "Submit" });
    else if (r.state === "submitted")
      tasks.push(checker ? { ...base, tone: "todo", detail: `Submitted by ${r.submitted_by} · awaiting your approval`, action: "Approve" }
        : { ...base, tone: "wait", detail: "Waiting for the checker", action: "Open" });
  }
  // An approved Final EMSIS with no stage 2 yet: the next step is to check it against SAP.
  if (maker) {
    const done = new Set(stage2.map((r) => r.month));
    const seen = new Set<string>();
    for (const r of allRevenue) {
      if (r.state !== "approved" || done.has(r.month) || seen.has(r.month) || inClose.has(r.month)) continue;
      seen.add(r.month);
      tasks.push({ key: `s2-start-${r.id}`, icon: Scale, module: "Revenue reco · stage 2", title: `${monthLabel(r.month)} · EMSIS vs SAP`,
        tone: "todo", detail: "Stage 1 is approved · check the Final EMSIS against SAP", action: "Start stage 2",
        href: `/revenue/stage2/new?stage1=${r.id}` });
    }
  }
  for (const r of stage3) {
    if (inClose.has(r.month)) continue;
    const base = { key: `s3-${r.id}`, icon: FileStack, module: "Revenue reco · stage 3", title: `${monthLabel(r.month)} · manual entries`, href: `/revenue/stage3/runs/${r.id}` };
    const pending = r.pending.items + r.pending.proposals;
    if (r.state === "draft" && maker)
      tasks.push(pending
        ? { ...base, tone: "todo", detail: `${number(pending)} decision${pending === 1 ? "" : "s"} to make (manual entries and adjustments)`, action: "Review" }
        : { ...base, tone: "done", detail: "Every item decided · final revenue file ready to submit", action: "Submit" });
    else if (r.state === "submitted")
      tasks.push(checker ? { ...base, tone: "todo", detail: `Submitted by ${r.submitted_by} · awaiting your approval`, action: "Approve" }
        : { ...base, tone: "wait", detail: "Waiting for the checker", action: "Open" });
  }
  // An approved stage 2 with no stage 3 yet: the next step is the manual entries and the final revenue file.
  if (maker) {
    const done = new Set(stage3.map((r) => r.month));
    const seen = new Set<string>();
    for (const r of stage2) {
      if (r.state !== "approved" || done.has(r.month) || seen.has(r.month) || inClose.has(r.month)) continue;
      seen.add(r.month);
      tasks.push({ key: `s3-start-${r.id}`, icon: FileStack, module: "Revenue reco · stage 3", title: `${monthLabel(r.month)} · manual entries`,
        tone: "todo", detail: "Stage 2 is approved · reconcile the manual entry trackers and build the final revenue file", action: "Start stage 3",
        href: `/revenue/stage3/new?stage2=${r.id}` });
    }
  }
  const order = { todo: 0, done: 1, wait: 2 };
  return tasks.sort((a, b) => order[a.tone] - order[b.tone]);
}

function ModuleCard({ icon: Icon, title, description, href, newHref, newLabel, latest, allLabel = "All reconciliations" }: {
  icon: LucideIcon;
  title: string;
  description: string;
  href: string;
  newHref?: string;
  newLabel: string;
  latest: ReactNode;
  /** Empty string hides the list button (a module with nothing saved to list). */
  allLabel?: string;
}) {
  return (
    <Card className="flex flex-col p-5">
      <div className="flex items-start gap-3">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700"><Icon size={20} /></span>
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-slate-900">{title}</h2>
          <p className="text-sm text-slate-500">{description}</p>
        </div>
      </div>
      <div className="mt-4 flex-1 rounded-lg bg-slate-50 px-3 py-2.5 text-sm">{latest}</div>
      <div className="mt-4 flex flex-wrap gap-2">
        {allLabel && <LinkButton to={href} variant="secondary">{allLabel}</LinkButton>}
        {newHref && <LinkButton to={newHref}><Plus size={16} /> {newLabel}</LinkButton>}
      </div>
    </Card>
  );
}

export function Home() {
  const user = useUser();
  const revenue = useQuery({ queryKey: ["runs"], queryFn: () => api<RunListItem[]>("/api/revenue/runs") });
  const bank = useQuery({ queryKey: ["bank-runs"], queryFn: () => api<BankRunListItem[]>("/api/bank/runs") });
  const stage2 = useQuery({ queryKey: ["stage2-runs"], queryFn: () => api<Stage2RunListItem[]>("/api/revenue/stage2/runs") });
  const stage3 = useQuery({ queryKey: ["stage3-runs"], queryFn: () => api<Stage3RunListItem[]>("/api/revenue/stage3/runs") });
  const closes = useQuery({ queryKey: ["closes"], queryFn: () => api<CloseListItem[]>("/api/revenue/close") });
  // Open runs only: their full record has the decisions still to make (same cache as the run pages).
  const closeMonths = new Set((closes.data ?? []).map((c) => c.month));
  const openRevenue = (revenue.data ?? []).filter((r) => r.state !== "approved" && !closeMonths.has(r.month));
  const openBank = (bank.data ?? []).filter((r) => r.state !== "approved");
  const revenueDetail = useQueries({
    queries: openRevenue.map((r) => ({ queryKey: ["run", r.id], queryFn: () => api<Run>(`/api/revenue/runs/${r.id}`) })),
  });
  const bankDetail = useQueries({
    queries: openBank.map((r) => ({ queryKey: ["bank-run", r.id], queryFn: () => api<BankRun>(`/api/bank/runs/${r.id}`) })),
  });
  const loading = revenue.isLoading || bank.isLoading || stage2.isLoading || stage3.isLoading || closes.isLoading || revenueDetail.some((q) => q.isLoading) || bankDetail.some((q) => q.isLoading);
  const tasks = loading ? [] : tasksFor(user, revenueDetail.flatMap((q) => (q.data ? [q.data] : [])), bankDetail.flatMap((q) => (q.data ? [q.data] : [])),
    stage2.data ?? [], revenue.data ?? [], stage3.data ?? [], closes.data ?? []);
  const firstName = user.display_name.replace(/\s*\(.*\)$/, "").split(" ")[0];
  const latestClose = closes.data?.[0];
  const latestBank = bank.data?.[0];
  const cmsRuns = useQuery({ queryKey: ["cms-runs"], queryFn: fetchRuns });
  const latestCms = cmsRuns.data?.[0];
  const maker = can(user, "maker");

  return (
    <div className="space-y-6">
      <PageHeader title={`${greeting()}, ${firstName}`} tabTitle="Home"
        description="What needs you today across revenue and bank reconciliations. Everything stays inside ENIL's network." />

      {(revenue.error || bank.error) && <Alert level="error">{(revenue.error ?? bank.error)?.message}</Alert>}

      <Card>
        <CardHeader title="Needs your attention" description={loading ? undefined : tasks.length ? `${tasks.filter((t) => t.tone !== "wait").length} to act on` : undefined} />
        {loading ? (
          <PageLoader />
        ) : tasks.length === 0 ? (
          <EmptyState icon={<CheckCircle2 size={22} />} title="All caught up">Nothing is waiting on you. Start a new reconciliation when this month's files are ready.</EmptyState>
        ) : (
          <ul className="divide-y divide-slate-100">
            {tasks.map((t) => {
              const tone = toneStyle[t.tone];
              const ToneIcon = tone.icon;
              return (
                <li key={t.key} className="flex flex-wrap items-center gap-3 px-4 py-3.5 sm:flex-nowrap">
                  <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-full", tone.cls)}><ToneIcon size={17} /></span>
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-medium tracking-wide text-slate-500 uppercase">{t.module}</div>
                    <div className="font-semibold text-slate-900">{t.title}</div>
                    <div className="text-sm text-slate-600">{t.detail}</div>
                  </div>
                  <LinkButton to={t.href} variant={t.tone === "wait" ? "secondary" : "primary"} className="w-full sm:w-auto">
                    {t.action} <ArrowRight size={16} />
                  </LinkButton>
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        <ModuleCard icon={FileBarChart2} title="Revenue reconciliation" description="Each month in one place: OBR vs EMSIS, EMSIS vs SAP, then the manual entries and the final revenue file. One sign-off per month."
          href="/revenue/close" newHref={maker ? "/revenue/close" : undefined} newLabel="Start a month"
          latest={latestClose ? (
            <span className="flex flex-wrap items-center justify-between gap-2"><span>Latest: <b className="font-medium">{monthLabel(latestClose.month)}</b></span><StateBadge state={latestClose.state} /></span>
          ) : <span className="text-slate-500">{closes.isLoading ? "Loading…" : "No month started yet."}</span>} />
        <ModuleCard icon={Banknote} title="Bank reconciliation" description="SAP bank GL against the bank statement, with the BRS and suggested entries. Any bank's statement."
          href="/bank" newHref={maker ? "/bank/new" : undefined} newLabel="New bank reco"
          latest={latestBank ? (
            <span className="flex flex-wrap items-center justify-between gap-2"><span>Latest: <b className="font-medium">{latestBank.account} · {monthName(latestBank.month)}</b></span><StateBadge state={latestBank.state} /></span>
          ) : <span className="text-slate-500">{bank.isLoading ? "Loading…" : "No reconciliations yet."}</span>} />
        <ModuleCard icon={ArrowLeftRight} title="Bank/SAP vs CMS reconciliation" description="CMS collections against the bank statement or the SAP GL, by value date, location and debit/credit, with an Excel summary."
          href="/bank/cms/runs" newHref={maker ? "/bank/cms" : undefined} newLabel="New CMS reco"
          latest={latestCms ? (
            <span>Latest: <b className="font-medium">#{latestCms.id} · {modeLabel(latestCms.mode)}</b></span>
          ) : <span className="text-slate-500">{cmsRuns.isLoading ? "Loading…" : "No CMS reconciliations yet."}</span>} />
      </div>
    </div>
  );
}
