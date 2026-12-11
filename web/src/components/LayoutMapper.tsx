import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { Columns3, Save, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { api, ApiError, post, type Upload } from "../lib/api";
import { AMOUNT_STYLE_LABEL, BALANCE_MODE_LABEL, type Detection, type LayoutPreview, type LayoutRole, type StatementLayoutItem } from "../lib/bank";
import { number, rupees } from "../lib/format";
import { Problems } from "./DropZone";
import { useToast } from "./toast";
import { Alert, Badge, Button, Card, CardHeader, Checklist, Field, Input, Select, Spinner, cn } from "./ui";

type Columns = Partial<Record<LayoutRole, number>>;

const KNOWN_BANKS = ["HDFC", "ICICI", "SBI", "AXIS", "KOTAK", "YES", "IDFC", "INDUSIND", "CITI", "HSBC", "SCB", "BOB", "PNB", "CANARA", "UNION"];
const guessBank = (fileName: string) => KNOWN_BANKS.find((b) => fileName.toUpperCase().includes(b)) ?? "";

function amountStyle(c: Columns) {
  if (c.debit !== undefined && c.credit !== undefined) return "separate" as const;
  if (c.amount !== undefined && c.drcr !== undefined) return "amount_drcr" as const;
  return "signed" as const;
}

function missing(c: Columns, roles: Detection["roles"]): string[] {
  const out: string[] = [];
  if (c.date === undefined) out.push(roles.date);
  if (c.description === undefined) out.push(roles.description);
  const hasAmount = (c.debit !== undefined && c.credit !== undefined) || c.amount !== undefined;
  if (!hasAmount) out.push("Debit + Credit, or one Amount column");
  return out;
}

/** First upload of a statement layout: the Hub's guess per column, checked live against the file's own balances. */
export function LayoutMapper({ upload, onSaved }: { upload: Upload; onSaved: (u: Upload) => void }) {
  const toast = useToast();
  const detection = useQuery({
    queryKey: ["layout-detect", upload.id],
    queryFn: () => api<Detection>(`/api/bank/layouts/detect/${upload.id}`),
    staleTime: Infinity,
  });
  const [columns, setColumns] = useState<Columns>({});
  const [invert, setInvert] = useState(false);
  const [bank, setBank] = useState(() => guessBank(upload.file_name));
  const [name, setName] = useState("");
  useEffect(() => {
    if (detection.data) setColumns(detection.data.columns);
  }, [detection.data]);

  const d = detection.data;
  const gaps = d ? missing(columns, d.roles) : [];
  const style = amountStyle(columns);
  const preview = useQuery({
    queryKey: ["layout-preview", upload.id, columns, invert],
    queryFn: () => post<LayoutPreview>("/api/bank/layouts/preview", { upload_id: upload.id, columns, invert_sign: invert }),
    enabled: !!d && gaps.length === 0,
    placeholderData: keepPreviousData,
    retry: false,
  });
  const save = useMutation({
    mutationFn: () =>
      post<{ upload: Upload; layout: StatementLayoutItem }>("/api/bank/layouts", {
        upload_id: upload.id, columns, invert_sign: invert, bank: bank.trim(), name: (name.trim() || `${bank.trim()} statement`),
      }),
    onSuccess: (r) => {
      toast(`Layout “${r.layout.name}” saved. Next month this bank's file is recognised automatically.`);
      onSaved(r.upload);
    },
  });

  const roleAt = useMemo(() => {
    const at: Record<number, LayoutRole> = {};
    for (const [role, c] of Object.entries(columns)) at[c as number] = role as LayoutRole;
    return at;
  }, [columns]);

  const choose = (col: number, role: LayoutRole | "") => {
    const next: Columns = {};
    for (const [r, c] of Object.entries(columns)) if (c !== col && r !== role) next[r as LayoutRole] = c;
    if (role) next[role] = col;
    setColumns(next);
  };

  if (detection.isLoading) return <Card className="flex items-center gap-3 p-5 text-sm text-slate-600"><Spinner small /> Reading the statement's columns…</Card>;
  if (detection.error || !d) return <Alert level="error">{detection.error?.message ?? "Could not read the statement"}</Alert>;

  const p = preview.data;
  const fresh = !!p && !preview.isPlaceholderData && gaps.length === 0;
  const proved = fresh && p.ok && (p.layout.balance_mode === "per_row" || p.layout.balance_mode === "marker_rows");
  const previewError = preview.error instanceof ApiError ? preview.error : null;
  const canSave = fresh && p.ok && bank.trim().length >= 2 && !save.isPending;

  return (
    <Card className="border-sky-200">
      <CardHeader
        icon={<Columns3 size={16} />}
        title="New statement layout: which column is which?"
        description={`The Hub has not seen this layout before. It has guessed each column of ${d.file_name}; check the guesses (amber = less sure), fix any, and save once. Next month this bank's file is read automatically.`}
      />
      <div className="space-y-5 p-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Bank" hint="Shown on runs and the BRS">
            <Input value={bank} onChange={(e) => setBank(e.target.value.toUpperCase())} placeholder="e.g. ICICI" maxLength={64} />
          </Field>
          <Field label="Layout name" hint="Helps tell two exports of one bank apart">
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder={`${bank || "Bank"} statement`} maxLength={128} />
          </Field>
          <Field label="Amounts" hint={style === "signed" ? undefined : "Follows from the columns chosen"}>
            <div className="space-y-1.5 pt-1.5 text-sm text-slate-700">
              <div>{AMOUNT_STYLE_LABEL[style]}</div>
              {style === "signed" && (
                <label className="flex items-center gap-2 text-slate-600">
                  <input type="checkbox" checked={invert} onChange={(e) => setInvert(e.target.checked)} className="h-4 w-4 rounded border-slate-300 accent-brand-600" />
                  Plus amounts are money out
                </label>
              )}
            </div>
          </Field>
        </div>

        <div>
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2 text-xs text-slate-500">
            <span>
              Headings on row {d.header_row}
              {d.header_rows > 1 && ` (over ${d.header_rows} rows)`}
              {d.sheet && !["text", "html"].includes(d.sheet) && ` of sheet “${d.sheet}”`} · first {d.sample.length} rows shown
            </span>
            <span>Pick “—” for columns the Hub does not need</span>
          </div>
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="min-w-full text-sm">
              <thead>
                <tr className="bg-slate-50">
                  {d.headers.map((h, c) => {
                    const role = roleAt[c];
                    const low = role && d.confidence[role] === "low";
                    return (
                      <th key={c} className="min-w-44 border-b border-slate-200 p-2 text-left align-top font-normal">
                        <Select
                          aria-label={`Field for column ${h || c + 1}`}
                          value={role ?? ""}
                          disabled={!h}
                          onChange={(e) => choose(c, e.target.value as LayoutRole | "")}
                          className={cn("w-full text-xs", role && "border-sky-300 bg-sky-50 font-medium text-sky-900", low && "border-amber-400 bg-amber-50 text-amber-900")}
                        >
                          <option value="">—</option>
                          {Object.entries(d.roles).map(([r, label]) => (
                            <option key={r} value={r}>{label}</option>
                          ))}
                        </Select>
                        <div className="mt-1.5 truncate text-xs font-semibold text-slate-700" title={h}>{h || <span className="text-slate-400">(no heading)</span>}</div>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody className="num">
                {d.sample.map((row, i) => (
                  <tr key={i} className="border-t border-slate-100">
                    {row.map((cell, c) => (
                      <td key={c} className={cn("max-w-64 truncate px-2 py-1.5 text-xs text-slate-700", roleAt[c] && "bg-sky-50/40")} title={cell}>{cell}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
          <div className="space-y-3">
            <div className="flex items-center gap-2 text-sm font-medium text-slate-700">
              <ShieldCheck size={16} className="text-slate-500" /> Check against the file
              {preview.isFetching && <Spinner small />}
            </div>
            <Checklist
              items={[
                { label: "Date, narration and amount columns chosen", ok: gaps.length === 0, hint: gaps.length ? `Still needed: ${gaps.join(", ")}` : undefined },
                {
                  label: "Every row reads cleanly",
                  ok: fresh && !p.problems.some((x) => x.level === "error" && !x.message.includes("running balance")),
                  pending: !fresh,
                },
                {
                  label: "Running balance proves every amount and that no row is missing",
                  ok: proved,
                  pending: !fresh,
                  hint: fresh && p.ok && !proved ? "No balance column chosen: completeness cannot be proved" : fresh ? BALANCE_MODE_LABEL[p.layout.balance_mode] : undefined,
                },
              ]}
            />
            {fresh && (
              <dl className="num grid grid-cols-2 gap-x-4 gap-y-1.5 rounded-lg bg-slate-50 p-3 text-sm">
                <dt className="text-slate-500">Transactions</dt>
                <dd className="font-medium">{number(p.rows)}</dd>
                <dt className="text-slate-500">Opening balance</dt>
                <dd className="font-medium">{rupees(p.opening_paise)}</dd>
                <dt className="text-slate-500">Money in</dt>
                <dd className="font-medium text-emerald-700">{rupees(p.credits_paise)}</dd>
                <dt className="text-slate-500">Money out</dt>
                <dd className="font-medium text-red-700">{rupees(p.debits_paise)}</dd>
                <dt className="text-slate-500">Closing balance</dt>
                <dd className="font-medium">{rupees(p.closing_paise)}</dd>
              </dl>
            )}
            {fresh && <p className="text-xs text-slate-500">Compare opening, closing and the totals with the bank portal.</p>}
          </div>

          <div className="min-w-0 space-y-2">
            <div className="text-sm font-medium text-slate-700">How the Hub reads the first lines</div>
            {fresh ? (
              <div className="overflow-x-auto rounded-lg border border-slate-200">
                <table className="min-w-full text-xs">
                  <thead className="bg-slate-50 text-left text-slate-500">
                    <tr>
                      <th className="px-2 py-1.5 font-medium">Date</th>
                      <th className="px-2 py-1.5 font-medium">Narration</th>
                      <th className="px-2 py-1.5 font-medium">Reference</th>
                      <th className="px-2 py-1.5 text-right font-medium">Amount</th>
                    </tr>
                  </thead>
                  <tbody className="num">
                    {p.lines.slice(0, 8).map((l) => (
                      <tr key={l.excel_row} className="border-t border-slate-100">
                        <td className="whitespace-nowrap px-2 py-1.5">{l.date}</td>
                        <td className="max-w-72 truncate px-2 py-1.5" title={l.description}>{l.description}</td>
                        <td className="max-w-40 truncate px-2 py-1.5" title={l.reference}>{l.reference}</td>
                        <td className={cn("whitespace-nowrap px-2 py-1.5 text-right font-medium", l.amount < 0 ? "text-red-700" : "text-emerald-700")}>{rupees(l.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="rounded-lg border border-dashed border-slate-300 p-4 text-sm text-slate-500">
                {gaps.length ? "Choose the missing columns to see how the file reads." : "Checking…"}
              </p>
            )}
            {fresh && <p className="text-xs text-slate-500">Money out should be red (minus), money in green.</p>}
          </div>
        </div>

        {previewError && <Alert level="error">{previewError.message}</Alert>}
        {previewError && <Problems problems={previewError.problems} />}
        {fresh && <Problems problems={p.problems} />}
        {save.error && <Alert level="error">{save.error.message}</Alert>}

        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-slate-100 pt-4">
          {fresh && p.ok && bank.trim().length < 2 && <span className="text-sm text-slate-500">Name the bank to save</span>}
          {fresh && !p.ok && <Badge tone="bad">Fix the columns: the file does not check out</Badge>}
          <Button disabled={!canSave} loading={save.isPending} onClick={() => save.mutate()}>
            {!save.isPending && <Save size={16} />} Save layout and use this file
          </Button>
        </div>
      </div>
    </Card>
  );
}
