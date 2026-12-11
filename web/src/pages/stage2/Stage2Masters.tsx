import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileStack, History, Import, Plus, Search, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { can, useUser } from "../../auth";
import { DropZone } from "../../components/DropZone";
import { SaveBar } from "../../components/SaveBar";
import { useToast } from "../../components/toast";
import { Alert, Badge, Button, Card, CardHeader, Field, Input, PageHeader, PageLoader, Tabs, cn } from "../../components/ui";
import { api, post, put, type Upload } from "../../lib/api";
import { dateTime, number } from "../../lib/format";
import type { Masters, MastersInfo } from "../../lib/stage2";

const crumbs = [{ label: "Revenue reco", to: "/revenue" }, { label: "Masters" }];
type MapName = "frequencies" | "verticals" | "sales_team_stations" | "final_categories" | "final_category_overrides";
const MAPS: { value: MapName; label: string; unit: string; code: string; name: string; hint: string }[] = [
  { value: "frequencies", label: "Stations", unit: "stations", code: "Frequency (PC first 6)", name: "Freq Name", hint: "The station of each frequency: the profit centre's first 6 characters, e.g. P290220300 → P29022 → Bangalore -2 (95)." },
  { value: "verticals", label: "Verticals", unit: "verticals", code: "Vertical (PC digits 6–7)", name: "Category", hint: "Finance's Category per vertical: the 6th and 7th digits after the “P”, e.g. P290220300 → 03 → MAE." },
  { value: "sales_team_stations", label: "Sales teams → B-Basis", unit: "sales teams", code: "Sales Team Name", name: "B-Basis station", hint: "Final revenue file (stage 3): the B-Basis station of each EMSIS Sales Team Name, e.g. NOIDA MIRCHI 98.3 FCT → Delhi - (98.3). Classification-B is that station's classification." },
  { value: "final_categories", label: "Final categories", unit: "RO categories", code: "RO Category Name", name: "Final Category", hint: "Final revenue file (stage 3): Finance's Final Category for each EMSIS RO Category Name." },
  { value: "final_category_overrides", label: "Category overrides", unit: "overrides", code: "RO Category | Adv ID", name: "Final Category", hint: "Final revenue file (stage 3): advertisers whose Final Category differs from their RO Category's (e.g. under Others, School, Local Govt bodies). The code is the RO Category Name and the Adv ID joined by “|”." },
];
type Tab = MapName | "stations" | "childio" | "manual";
const list = (text: string) => text.split(",").map((v) => v.trim()).filter(Boolean);

/** A comma-separated list box that keeps what is typed (a trailing comma, a space) while it is being edited. */
function ListInput({ value, onChange, disabled, upper = false }: {
  value: string[];
  onChange: (next: string[]) => void;
  disabled: boolean;
  upper?: boolean;
}) {
  const [text, setText] = useState(value.join(", "));
  useEffect(() => {
    setText((current) => (list(current).join(",") === value.join(",") ? current : value.join(", ")));
  }, [value]);
  return (
    <Input value={text} disabled={disabled} onChange={(e) => {
      const next = upper ? e.target.value.toUpperCase() : e.target.value;
      setText(next);
      onChange(list(next));
    }} />
  );
}
const SHOWN = 300;

function MapEditor({ values, onChange, editable, codeLabel, nameLabel }: {
  values: Record<string, string>;
  onChange: (next: Record<string, string>) => void;
  editable: boolean;
  codeLabel: string;
  nameLabel: string;
}) {
  const [search, setSearch] = useState("");
  const [newCode, setNewCode] = useState("");
  const [newName, setNewName] = useState("");
  const entries = useMemo(() => {
    const q = search.trim().toLowerCase();
    return Object.entries(values).filter(([c, n]) => !q || c.toLowerCase().includes(q) || n.toLowerCase().includes(q)).sort(([a], [b]) => a.localeCompare(b));
  }, [values, search]);
  const add = () => {
    onChange({ ...values, [newCode.trim()]: newName.trim() });
    setNewCode("");
    setNewName("");
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative w-full sm:w-72">
          <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
          <Input type="search" placeholder="Search code or name" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" aria-label="Search" />
        </div>
        <span className="num text-xs text-slate-500">
          {number(entries.length)} of {number(Object.keys(values).length)}{entries.length > SHOWN && ` · first ${SHOWN} shown, search to narrow`}
        </span>
      </div>
      {editable && (
        <div className="flex flex-wrap items-end gap-2 rounded-lg bg-slate-50 p-3">
          <Field label={codeLabel}><Input value={newCode} onChange={(e) => setNewCode(e.target.value)} className="w-44 bg-white" /></Field>
          <Field label={nameLabel}><Input value={newName} onChange={(e) => setNewName(e.target.value)} className="w-56 bg-white" /></Field>
          <Button variant="secondary" disabled={!newCode.trim() || !newName.trim()} onClick={add}><Plus size={16} /> Add or replace</Button>
        </div>
      )}
      {entries.length === 0 ? (
        <p className="rounded-md bg-slate-50 px-3 py-6 text-center text-sm text-slate-500">Nothing here yet{editable ? "" : ". Import Finance's working file to fill it"}.</p>
      ) : (
        <div className="max-h-[480px] overflow-auto rounded-lg border border-slate-200">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-slate-50 text-left text-xs font-medium text-slate-500">
              <tr><th className="px-3 py-2 font-medium">{codeLabel}</th><th className="px-3 py-2 font-medium">{nameLabel}</th>{editable && <th className="w-10" />}</tr>
            </thead>
            <tbody>
              {entries.slice(0, SHOWN).map(([code, name]) => (
                <tr key={code} className="border-t border-slate-100">
                  <td className="num px-3 py-1.5 font-medium">{code}</td>
                  <td className="px-3 py-1.5">
                    {editable ? (
                      <Input value={name} onChange={(e) => onChange({ ...values, [code]: e.target.value })} className="py-1" aria-label={`${nameLabel} for ${code}`} />
                    ) : name}
                  </td>
                  {editable && (
                    <td className="px-2">
                      <button onClick={() => { const next = { ...values }; delete next[code]; onChange(next); }}
                        className="rounded p-1.5 text-slate-500 hover:bg-red-50 hover:text-red-700" title="Remove" aria-label={`Remove ${code}`}>
                        <Trash2 size={15} />
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function ImportCard({ onDone }: { onDone: () => void }) {
  const toast = useToast();
  const [upload, setUpload] = useState<Upload | null>(null);
  const [note, setNote] = useState("");
  const run = useMutation({
    mutationFn: () => post<{ version: number; report: { frequencies: number; verticals: number; conflicts: Record<string, number> } }>(
      "/api/revenue/stage2/masters/import", { upload_id: upload!.id, note }),
    onSuccess: (r) => {
      toast(`Masters version ${r.version}: ${r.report.frequencies} stations, ${r.report.verticals} verticals imported`);
      setUpload(null);
      setNote("");
      onDone();
    },
  });
  return (
    <Card>
      <CardHeader icon={<Import size={16} />} title="Import from Finance's working file"
        description="Reads station names and verticals from the Rev Dump_Final sheet (Profit Ctr, Freq Name, Vertical, Category), e.g. Rev Dump_Jul26_Working.xlsb. Saved as a new version." />
      <div className="grid grid-cols-1 gap-4 p-4 md:grid-cols-[1fr_1fr]">
        <DropZone step={1} source="stage2_working" title="Working file" hint="Finance's worked stage 2 file" upload={upload} onUploaded={setUpload}
          showTotals={false} note={upload && <p className="text-sm text-slate-600">{number(upload.rows)} rows read from Rev Dump_Final.</p>} />
        <div className="space-y-3">
          <Field label="Note (kept in the history)"><Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. July 2026 working file" /></Field>
          <Button disabled={!upload?.ok} loading={run.isPending} onClick={() => run.mutate()}><Import size={16} /> Import masters</Button>
          {run.error && <Alert level="error">{run.error.message}</Alert>}
          <p className="text-xs text-slate-500">Stations are replaced by the file's; verticals found in the file are added to the defaults. Parent IOs are not taken from here: they come from the PTOC report uploaded with each month's run. Past runs keep the version they used.</p>
        </div>
      </div>
    </Card>
  );
}

function FinalImportCard({ onDone }: { onDone: () => void }) {
  const toast = useToast();
  const [upload, setUpload] = useState<Upload | null>(null);
  const [note, setNote] = useState("");
  const run = useMutation({
    mutationFn: () => post<{ version: number; report: { stations: number; sales_teams: number; final_categories: number; advertiser_overrides: number } }>(
      "/api/revenue/stage2/masters/import-final", { upload_id: upload!.id, note }),
    onSuccess: (r) => {
      toast(`Masters version ${r.version}: ${r.report.stations} stations, ${r.report.sales_teams} sales teams, ${r.report.final_categories} categories imported`);
      setUpload(null);
      setNote("");
      onDone();
    },
  });
  return (
    <Card>
      <CardHeader icon={<FileStack size={16} />} title="Import from a final revenue file"
        description="Reads the MIS columns of an earlier month's final file (e.g. Book7.xlsx): station Sl.No., classification and Top 8/27, Sales Team → B-Basis, RO Category → Final Category and the advertiser overrides. Saved as a new version." />
      <div className="grid grid-cols-1 gap-4 p-4 md:grid-cols-[1fr_1fr]">
        <DropZone step={1} source="final_revenue" title="Final revenue file" hint="Finance's final revenue file (72 columns)" upload={upload} onUploaded={setUpload}
          showTotals={false} note={upload && <p className="text-sm text-slate-600">{number(upload.rows)} rows read.</p>} />
        <div className="space-y-3">
          <Field label="Note (kept in the history)"><Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. July 2026 final file (Book7)" /></Field>
          <Button disabled={!upload?.ok} loading={run.isPending} onClick={() => run.mutate()}><Import size={16} /> Import MIS lookups</Button>
          {run.error && <Alert level="error">{run.error.message}</Alert>}
          <p className="text-xs text-slate-500">What the file has replaces the same entries; everything else is kept. Stage 3 uses these to fill the final file's MIS columns. Past runs keep the version they used.</p>
        </div>
      </div>
    </Card>
  );
}

function StationAttrs({ attrs }: { attrs: Masters["station_attrs"] }) {
  const rows = Object.entries(attrs).sort(([, a], [, b]) => (Number(a.sl_no) || 9999) - (Number(b.sl_no) || 9999));
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        Final revenue file (stage 3): A Sl.No., Classification - A and Top 8/27 Stations per station. These come from the final file import above.
      </p>
      {rows.length === 0 ? (
        <p className="rounded-md bg-slate-50 px-3 py-6 text-center text-sm text-slate-500">Nothing here yet. Import an earlier final revenue file to fill it.</p>
      ) : (
        <div className="max-h-[480px] overflow-auto rounded-lg border border-slate-200">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-slate-50 text-left text-xs text-slate-500">
              <tr><th className="px-3 py-2 font-medium">Station</th><th className="px-3 py-2 font-medium">A Sl.No.</th><th className="px-3 py-2 font-medium">Classification</th><th className="px-3 py-2 font-medium">Top 8/27 Stations</th></tr>
            </thead>
            <tbody>
              {rows.map(([name, a]) => (
                <tr key={name} className="border-t border-slate-100">
                  <td className="px-3 py-1.5 font-medium">{name}</td>
                  <td className="num px-3 py-1.5">{a.sl_no || "—"}</td>
                  <td className="px-3 py-1.5">{a.classification || "—"}</td>
                  <td className="px-3 py-1.5">{a.top || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export function Stage2Masters() {
  const user = useUser();
  const client = useQueryClient();
  const toast = useToast();
  const info = useQuery({ queryKey: ["stage2-masters"], queryFn: () => api<MastersInfo>("/api/revenue/stage2/masters") });
  const [draft, setDraft] = useState<Masters | null>(null);
  const [tab, setTab] = useState<Tab>("frequencies");
  const [note, setNote] = useState("");
  useEffect(() => { if (info.data) setDraft(info.data.active.masters); }, [info.data]);
  const save = useMutation({
    mutationFn: () => put("/api/revenue/stage2/masters", { masters: draft, note }),
    onSuccess: () => { setNote(""); toast("Masters saved as a new version"); client.invalidateQueries({ queryKey: ["stage2-masters"] }); },
  });

  const header = (
    <PageHeader title="Revenue masters" crumbs={crumbs}
      description="The lookups stages 2 and 3 use: station names, verticals, which IO types are child IOs, which SAP entries are manual, and the final revenue file's MIS columns. Parent IOs come from each month's PTOC upload. Each change is a new version; past runs keep the version they used." />
  );
  if (!info.data || !draft) return <div className="space-y-5">{header}{info.error ? <Alert level="error">{info.error.message}</Alert> : <PageLoader />}</div>;
  const active = info.data.active;
  const editable = can(user, "admin");
  const dirty = JSON.stringify(draft) !== JSON.stringify(active.masters);
  const map = MAPS.find((m) => m.value === tab);

  return (
    <div className="space-y-5">
      {header}
      <Card className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 text-sm">
        <span className="font-semibold">Version {active.version}</span>
        <span className="text-slate-500">{active.created_by ? `${active.created_by} · ` : ""}{dateTime(active.created_at)}</span>
        {active.note && <span className="text-slate-600">“{active.note}”</span>}
        <span className="ml-auto flex flex-wrap gap-1.5">
          {MAPS.map((m) => <Badge key={m.value} tone="neutral">{number(active.counts[m.value] ?? 0)} {m.unit}</Badge>)}
        </span>
      </Card>
      {!active.counts.frequencies && <Alert level="warning">No stations yet. Import Finance's working file below before the first stage 2 run.</Alert>}
      {can(user, "maker") && <ImportCard onDone={() => client.invalidateQueries({ queryKey: ["stage2-masters"] })} />}
      {can(user, "maker") && <FinalImportCard onDone={() => client.invalidateQueries({ queryKey: ["stage2-masters"] })} />}
      {!editable && <Alert level="info">Only admins edit masters by hand. Makers refresh them by importing Finance's working file.</Alert>}

      <Card>
        <Tabs label="Masters" value={tab} onChange={setTab}
          tabs={[...MAPS.map((m) => ({ value: m.value as Tab, label: m.label, count: Object.keys(draft[m.value] ?? {}).length })),
            { value: "stations", label: "Station attributes", count: Object.keys(draft.station_attrs ?? {}).length },
            { value: "childio", label: "Child IO types" }, { value: "manual", label: "System document types" }]} />
        <div className="space-y-3 p-4">
          {map ? (
            <>
              <p className="text-sm text-slate-600">{map.hint}</p>
              <MapEditor key={map.value} values={draft[map.value] ?? {}} editable={editable} codeLabel={map.code} nameLabel={map.name}
                onChange={(next) => setDraft({ ...draft, [map.value]: next })} />
            </>
          ) : tab === "stations" ? (
            <StationAttrs attrs={draft.station_attrs ?? {}} />
          ) : tab === "childio" ? (
            <div className="space-y-3">
              <p className="text-sm text-slate-600">
                Which orders are child IOs. A child IO is rolled up to its Parent IO from the month's PTOC report; any other order is its own Parent
                IO. The rule looks at the IO type, the first 4 digits of the order: e.g. 8650… and 8750… end in 50, 8111… ends in 111.
              </p>
              <div className="flex flex-wrap gap-4">
                <Field label="IO type ends in (comma separated)" hint="Finance's rule: 50, 111" className="w-72">
                  <ListInput value={draft.child_io_suffixes} disabled={!editable}
                    onChange={(next) => setDraft({ ...draft, child_io_suffixes: next })} />
                </Field>
                <Field label="Or IO type is (comma separated)" hint="Finance's rule: 8012 (rolls up to 8011 parents)" className="w-72">
                  <ListInput value={draft.child_io_types} disabled={!editable}
                    onChange={(next) => setDraft({ ...draft, child_io_types: next })} />
                </Field>
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              <p className="text-sm text-slate-600">
                SAP document types that EMSIS posts. Finance's rule: any other Type is a manual entry. Manual lines are left out of the
                Frequency, Vertical and Parent IO checks and listed under Manual entries (the document check).
              </p>
              <Field label="System document types (comma separated)" hint="Finance's rule: D1, D2" className="max-w-sm">
                <ListInput value={draft.system_types} disabled={!editable} upper
                  onChange={(next) => setDraft({ ...draft, system_types: next })} />
              </Field>
            </div>
          )}
        </div>
      </Card>

      {editable && dirty && (
        <SaveBar nextVersion={active.version + 1} note={note} onNote={setNote} onDiscard={() => setDraft(active.masters)}
          onSave={() => save.mutate()} saving={save.isPending} />
      )}
      {save.error && <Alert level="error">{save.error.message}</Alert>}

      <Card>
        <CardHeader title="History" icon={<History size={16} />} />
        <ol className="divide-y divide-slate-100 text-sm">
          {info.data.history.map((h) => (
            <li key={h.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-3">
              <span className="font-medium">Version {h.version}</span>
              {h.version === active.version && <Badge tone="good">Active</Badge>}
              <span className="text-xs text-slate-500">{h.created_by ? `${h.created_by} · ` : ""}{dateTime(h.created_at)}</span>
              {h.note && <span className="w-full text-slate-700">“{h.note}”</span>}
              <span className={cn("w-full text-xs text-slate-500")}>
                {MAPS.map((m) => `${number(h.counts[m.value] ?? 0)} ${m.unit}`).join(" · ")}
              </span>
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}
