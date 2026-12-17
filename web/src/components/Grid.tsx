import { AllCommunityModule, ModuleRegistry, themeQuartz, type ColDef } from "ag-grid-community";
import { AgGridReact } from "ag-grid-react";

import { rupees } from "../lib/format";

ModuleRegistry.registerModules([AllCommunityModule]);

const theme = themeQuartz.withParams({
  fontFamily: "inherit",
  fontSize: 13,
  headerFontSize: 12,
  headerFontWeight: 500,
  headerTextColor: "#64748b",
  headerBackgroundColor: "#f8fafc",
  foregroundColor: "#0f172a",
  borderColor: "#e2e8f0",
  rowHoverColor: "#f8fafc",
  selectedRowBackgroundColor: "#fff1f2",
  rowHeight: 38,
  headerHeight: 38,
  accentColor: "#c8102e",
  wrapperBorderRadius: 8,
});

export function Grid<T>({
  rows,
  columns,
  onRowClick,
  height = 520,
  getRowId,
  onSelect,
  emptyText = "Nothing to show",
}: {
  rows: T[];
  columns: ColDef<T>[];
  onRowClick?: (row: T) => void;
  height?: number;
  getRowId?: (row: T) => string;
  /** When set, rows get checkboxes and the current selection is reported. */
  onSelect?: (rows: T[]) => void;
  emptyText?: string;
}) {
  const compact = rows.length <= 12; // short lists size to their rows instead of leaving a blank box
  return (
    <div style={compact ? undefined : { height }}>
      <AgGridReact<T>
        theme={theme}
        domLayout={compact ? "autoHeight" : "normal"}
        rowData={rows}
        columnDefs={columns}
        defaultColDef={{ sortable: true, resizable: true, filter: true, wrapHeaderText: true, autoHeaderHeight: true }}
        onRowClicked={(e) => e.data && onRowClick?.(e.data)}
        getRowId={getRowId ? (p) => getRowId(p.data) : undefined}
        rowClass={onRowClick ? "cursor-pointer" : undefined}
        rowSelection={onSelect ? { mode: "multiRow", enableClickSelection: false } : undefined}
        onSelectionChanged={onSelect ? (e) => onSelect(e.api.getSelectedRows()) : undefined}
        overlayNoRowsTemplate={`<span class="text-sm text-slate-500">${emptyText}</span>`}
        suppressCellFocus
      />
    </div>
  );
}

export const moneyCol = { type: "rightAligned", cellClass: "num", filter: "agNumberColumnFilter" } as const;

/** Money in a grid: "−₹1,25,000.00", minus amounts in red. */
export const rupeeCol = {
  ...moneyCol,
  valueFormatter: (p: { value: number | null | undefined }) => rupees(p.value),
  cellClassRules: { "text-red-700": (p: { value: number | null | undefined }) => (p.value ?? 0) < 0 },
};
