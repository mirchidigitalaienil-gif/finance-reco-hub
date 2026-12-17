import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, FileSpreadsheet } from "lucide-react";
import { Fragment, useState } from "react";

import { api, put } from "../lib/api";
import { AMOUNT_STYLE_LABEL, BALANCE_MODE_LABEL, type LayoutsInfo, type StatementLayoutItem } from "../lib/bank";
import { dateTime } from "../lib/format";
import { useToast } from "./toast";
import { Alert, Badge, Button, Card, CardHeader, Input, Spinner } from "./ui";

/** Bank statement layouts the Hub knows. Makers add them while uploading; admins rename or retire them. */
export function StatementLayouts({ editable }: { editable: boolean }) {
  const info = useQuery({ queryKey: ["bank-layouts"], queryFn: () => api<LayoutsInfo>("/api/bank/layouts") });
  const [open, setOpen] = useState<string | null>(null);

  return (
    <Card>
      <CardHeader
        icon={<FileSpreadsheet size={16} />}
        title="Bank statement layouts"
        description="How each bank's export is read. A new layout is added the first time a maker uploads that bank's statement; it is then recognised automatically."
        action={info.data && <Badge tone="neutral">{info.data.items.length}</Badge>}
      />
      {info.isLoading && <div className="p-4"><Spinner small /></div>}
      {info.error && <Alert level="error" className="m-4">{info.error.message}</Alert>}
      {info.data && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="border-b border-slate-100 bg-slate-50/80 text-left text-xs font-medium text-slate-500">
              <tr>
                <th className="w-8 px-2 py-2" />
                <th className="px-3 py-2 font-medium">Bank</th>
                <th className="px-3 py-2 font-medium">Layout</th>
                <th className="px-3 py-2 font-medium">Amounts</th>
                <th className="px-3 py-2 font-medium">Balance check</th>
                <th className="px-3 py-2 text-right font-medium">Runs</th>
                <th className="px-3 py-2 font-medium">Added by</th>
                <th className="px-3 py-2 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {info.data.items.map((l) => (
                <Fragment key={l.code}>
                  <tr className="border-t border-slate-100">
                    <td className="px-2 py-2.5">
                      <button
                        onClick={() => setOpen(open === l.code ? null : l.code)}
                        className="rounded p-1 text-slate-500 hover:bg-slate-100"
                        aria-expanded={open === l.code}
                        aria-label={`Columns of ${l.name}`}
                      >
                        {open === l.code ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                      </button>
                    </td>
                    <td className="px-3 py-2.5 font-medium">{l.bank}</td>
                    <td className="px-3 py-2.5">
                      {l.name}
                      <span className="ml-1.5 text-xs text-slate-500">v{l.version}</span>
                    </td>
                    <td className="px-3 py-2.5 text-slate-700">{AMOUNT_STYLE_LABEL[l.layout.amount_style]}</td>
                    <td className="px-3 py-2.5 text-slate-700">{BALANCE_MODE_LABEL[l.layout.balance_mode]}</td>
                    <td className="num px-3 py-2.5 text-right">{l.runs}</td>
                    <td className="px-3 py-2.5 text-slate-600">
                      {l.created_by}
                      {l.created_at && <span className="block text-xs text-slate-500">{dateTime(l.created_at)}</span>}
                    </td>
                    <td className="px-3 py-2.5">{l.active ? <Badge tone="good">In use</Badge> : <Badge tone="neutral">Retired</Badge>}</td>
                  </tr>
                  {open === l.code && (
                    <tr className="bg-slate-50/60">
                      <td />
                      <td colSpan={7} className="px-3 pb-4 pt-1">
                        <LayoutDetail layout={l} roles={info.data.roles} editable={editable} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function LayoutDetail({ layout, roles, editable }: { layout: StatementLayoutItem; roles: LayoutsInfo["roles"]; editable: boolean }) {
  const client = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState(layout.name);
  const [bank, setBank] = useState(layout.bank);
  const change = useMutation({
    mutationFn: (body: { name?: string; bank?: string; active?: boolean; note: string }) => put<StatementLayoutItem>(`/api/bank/layouts/${layout.code}`, body),
    onSuccess: (l) => {
      toast(`${l.name}: saved as version ${l.version}`);
      client.invalidateQueries({ queryKey: ["bank-layouts"] });
    },
  });
  const renamed = name.trim() !== layout.name || bank.trim() !== layout.bank;

  return (
    <div className="space-y-3">
      <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-2 lg:grid-cols-3">
        {Object.entries(layout.layout.columns).map(([role, header]) => (
          <div key={role} className="flex gap-2">
            <dt className="text-slate-500">{roles[role as keyof typeof roles] ?? role}</dt>
            <dd className="font-medium text-slate-800">{header}</dd>
          </div>
        ))}
      </dl>
      {layout.note && <p className="text-xs text-slate-500">{layout.note}</p>}
      {editable && (
        <div className="flex flex-wrap items-end gap-2 border-t border-slate-200 pt-3">
          <label className="text-xs text-slate-500">
            Bank
            <Input value={bank} onChange={(e) => setBank(e.target.value.toUpperCase())} className="mt-1 w-28" />
          </label>
          <label className="text-xs text-slate-500">
            Layout name
            <Input value={name} onChange={(e) => setName(e.target.value)} className="mt-1 w-64" />
          </label>
          <Button variant="secondary" disabled={!renamed || name.trim().length < 2 || bank.trim().length < 2} loading={change.isPending}
            onClick={() => change.mutate({ name: name.trim(), bank: bank.trim(), note: "Renamed" })}>
            Save name
          </Button>
          <Button variant="ghost" loading={change.isPending}
            onClick={() => change.mutate({ active: !layout.active, note: layout.active ? "Retired" : "Back in use" })}>
            {layout.active ? "Retire" : "Put back in use"}
          </Button>
          {change.error && <Alert level="error" className="w-full">{change.error.message}</Alert>}
        </div>
      )}
    </div>
  );
}
