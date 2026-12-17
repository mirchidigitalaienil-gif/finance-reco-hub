import clsx from "clsx";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, Clock3, Info, ListChecks, XCircle } from "lucide-react";
import {
  useEffect,
  useId,
  useState,
  type AnchorHTMLAttributes,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { Link, type LinkProps } from "react-router-dom";
import { twMerge } from "tailwind-merge";

export const cn = (...parts: Parameters<typeof clsx>) => twMerge(clsx(parts));

type Variant = "primary" | "secondary" | "ghost" | "danger" | "success";
type Size = "sm" | "md";
const variants: Record<Variant, string> = {
  primary: "bg-brand-600 text-white shadow-sm hover:bg-brand-700 disabled:bg-slate-200 disabled:text-slate-500 disabled:shadow-none",
  secondary: "bg-white text-slate-800 border border-slate-300 shadow-sm hover:bg-slate-50 hover:border-slate-400 disabled:text-slate-400 disabled:hover:bg-white disabled:hover:border-slate-300",
  ghost: "text-slate-700 hover:bg-slate-100 disabled:text-slate-400",
  danger: "bg-white text-red-700 border border-red-300 shadow-sm hover:bg-red-50 disabled:text-red-300 disabled:border-red-200 disabled:hover:bg-white",
  success: "bg-emerald-600 text-white shadow-sm hover:bg-emerald-700 disabled:bg-slate-200 disabled:text-slate-500 disabled:shadow-none",
};
const sizes: Record<Size, string> = {
  sm: "px-2.5 py-1.5 text-xs gap-1.5",
  md: "px-3.5 py-2 text-sm gap-2",
};
const buttonBase = "inline-flex shrink-0 items-center justify-center rounded-md font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed";

export function buttonClass(variant: Variant = "primary", size: Size = "md", className?: string) {
  return cn(buttonBase, variants[variant], sizes[size], className);
}

export function Button({
  variant = "primary",
  size = "md",
  loading,
  className,
  children,
  disabled,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size; loading?: boolean }) {
  return (
    <button type="button" className={buttonClass(variant, size, className)} disabled={disabled || loading} {...props}>
      {loading && <Spinner small />}
      {children}
    </button>
  );
}

/** A router link styled as a button (a button inside a link is invalid HTML and breaks keyboard focus). */
export function LinkButton({ variant = "primary", size = "md", className, ...props }: LinkProps & { variant?: Variant; size?: Size }) {
  return <Link className={buttonClass(variant, size, className)} {...props} />;
}

/** A plain anchor (e.g. a file download) styled as a button. */
export function AnchorButton({ variant = "secondary", size = "md", className, ...props }: AnchorHTMLAttributes<HTMLAnchorElement> & { variant?: Variant; size?: Size }) {
  return <a className={buttonClass(variant, size, className)} {...props} />;
}

const fieldBase =
  "w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 outline-none transition-colors hover:border-slate-400 focus:border-sky-600 focus:ring-2 focus:ring-sky-100 focus-visible:outline-none disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-600 disabled:hover:border-slate-300";

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cn(fieldBase, className)} {...props} />;
}

export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn(fieldBase, "min-h-20 resize-y", className)} {...props} />;
}

export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(fieldBase, "pr-8", className)} {...props} />;
}

/** Label + control + optional hint, stacked. */
export function Field({ label, hint, children, className }: { label: ReactNode; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={cn("block text-sm", className)}>
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("rounded-xl border border-slate-200 bg-white shadow-sm", className)}>{children}</div>;
}

export function CardHeader({ title, description, action, icon }: { title: ReactNode; description?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
      <div className="flex min-w-0 items-center gap-2">
        {icon && <span className="text-slate-400">{icon}</span>}
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
          {description && <p className="text-xs text-slate-500">{description}</p>}
        </div>
      </div>
      {action}
    </div>
  );
}

export const statusTone: Record<string, string> = {
  Matched: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  Rounding: "bg-sky-50 text-sky-700 ring-sky-200",
  "Amount difference": "bg-red-50 text-red-700 ring-red-200",
  "Duration difference": "bg-amber-50 text-amber-800 ring-amber-200",
  "Only in OBR": "bg-orange-50 text-orange-700 ring-orange-200",
  "Only in EMSIS": "bg-violet-50 text-violet-700 ring-violet-200",
  Accepted: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  "Needs fix": "bg-amber-50 text-amber-800 ring-amber-200",
  draft: "bg-slate-100 text-slate-700 ring-slate-200",
  submitted: "bg-amber-50 text-amber-800 ring-amber-200",
  approved: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  good: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  bad: "bg-red-50 text-red-700 ring-red-200",
  warn: "bg-amber-50 text-amber-800 ring-amber-200",
  info: "bg-sky-50 text-sky-700 ring-sky-200",
  neutral: "bg-slate-100 text-slate-700 ring-slate-200",
};

export function Badge({ children, tone, className }: { children: ReactNode; tone?: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset",
        statusTone[tone ?? String(children)] ?? statusTone.neutral,
        className,
      )}
    >
      {children}
    </span>
  );
}

const stateLabel = { draft: "Draft", submitted: "Awaiting approval", approved: "Approved" } as const;
const stateIcon = { draft: CircleDashed, submitted: Clock3, approved: CheckCircle2 } as const;

/** Run workflow state with a readable label: draft → awaiting approval → approved. */
export function StateBadge({ state }: { state: keyof typeof stateLabel }) {
  const Icon = stateIcon[state];
  return (
    <Badge tone={state}>
      <Icon size={12} aria-hidden /> {stateLabel[state]}
    </Badge>
  );
}

const alertStyle = {
  error: { box: "border-red-200 bg-red-50 text-red-800", icon: XCircle, iconClass: "text-red-500" },
  warning: { box: "border-amber-200 bg-amber-50 text-amber-900", icon: AlertTriangle, iconClass: "text-amber-500" },
  info: { box: "border-sky-200 bg-sky-50 text-sky-900", icon: Info, iconClass: "text-sky-500" },
  ok: { box: "border-emerald-200 bg-emerald-50 text-emerald-800", icon: CheckCircle2, iconClass: "text-emerald-500" },
};

export function Alert({ level, title, children, className }: { level: keyof typeof alertStyle; title?: ReactNode; children?: ReactNode; className?: string }) {
  const s = alertStyle[level];
  const Icon = s.icon;
  return (
    <div role={level === "error" ? "alert" : "status"} className={cn("flex gap-2.5 rounded-lg border px-3 py-2.5 text-sm", s.box, className)}>
      <Icon size={16} className={cn("mt-0.5 shrink-0", s.iconClass)} aria-hidden />
      <div className="min-w-0">
        {title && <div className="font-medium">{title}</div>}
        {children}
      </div>
    </div>
  );
}

export function ProgressBar({ value, max, tone = "brand", className, label }: { value: number; max: number; tone?: "brand" | "good" | "warn"; className?: string; label?: string }) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 100;
  const color = { brand: "bg-brand-600", good: "bg-emerald-500", warn: "bg-amber-500" }[tone];
  return (
    <div
      role="progressbar"
      aria-valuenow={value}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-label={label}
      className={cn("h-1.5 w-full overflow-hidden rounded-full bg-slate-100", className)}
    >
      <div className={cn("h-full rounded-full transition-[width]", color)} style={{ width: `${pct}%` }} />
    </div>
  );
}

/** A small ⓘ that explains a term on hover or keyboard focus. */
export function Hint({ text, className }: { text: string; className?: string }) {
  const id = useId();
  return (
    <span className={cn("group relative inline-flex align-middle", className)}>
      <button type="button" aria-describedby={id} aria-label="What does this mean?"
        className="rounded-full text-slate-400 hover:text-slate-700 focus-visible:text-slate-700" onClick={(e) => e.stopPropagation()}>
        <Info size={14} aria-hidden />
      </button>
      <span id={id} role="tooltip"
        className="pointer-events-none absolute top-full left-1/2 z-50 mt-1.5 hidden w-64 max-w-[80vw] -translate-x-1/2 rounded-md bg-slate-900 px-2.5 py-2 text-left text-xs leading-snug font-normal whitespace-normal text-white normal-case shadow-lg group-focus-within:block group-hover:block">
        {text}
      </span>
    </span>
  );
}

const nextStepStyle = {
  todo: { box: "border-amber-200 bg-amber-50", icon: ListChecks, iconClass: "bg-amber-100 text-amber-700" },
  wait: { box: "border-sky-200 bg-sky-50", icon: Clock3, iconClass: "bg-sky-100 text-sky-700" },
  done: { box: "border-emerald-200 bg-emerald-50", icon: CheckCircle2, iconClass: "bg-emerald-100 text-emerald-700" },
};

/** The one thing to do next on a page, with the button that does it. */
export function NextStep({ tone, title, children, action }: { tone: keyof typeof nextStepStyle; title: ReactNode; children?: ReactNode; action?: ReactNode }) {
  const s = nextStepStyle[tone];
  const Icon = s.icon;
  return (
    <div role="status" className={cn("flex flex-col gap-3 rounded-xl border px-4 py-3.5 sm:flex-row sm:items-center", s.box)}>
      <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-full", s.iconClass)}>
        <Icon size={18} aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <div className="text-base font-semibold text-slate-900">{title}</div>
        {children && <div className="mt-0.5 text-sm text-slate-600">{children}</div>}
      </div>
      {action && <div className="flex shrink-0 flex-wrap gap-2">{action}</div>}
    </div>
  );
}

/** A card whose body folds away: supporting detail that is there when wanted, not in the way. */
export function Fold({ title, description, icon, badge, defaultOpen = false, children }: {
  title: ReactNode;
  description?: ReactNode;
  icon?: ReactNode;
  badge?: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <Card>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
        className="flex w-full items-center gap-3 rounded-xl px-4 py-3 text-left hover:bg-slate-50">
        {icon && <span className="shrink-0 text-slate-400">{icon}</span>}
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold text-slate-800">{title}</span>
          {description && <span className="block text-xs text-slate-500">{description}</span>}
        </span>
        {badge}
        <ChevronDown size={16} className={cn("shrink-0 text-slate-400 transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && <div className="border-t border-slate-100">{children}</div>}
    </Card>
  );
}

export function Stat({ label, value, sub, tone, progress, icon, hint }: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: "bad" | "good" | "warn";
  progress?: { value: number; max: number };
  icon?: ReactNode;
  /** Plain explanation shown behind an ⓘ next to the label. */
  hint?: string;
}) {
  return (
    <Card className="flex flex-col px-4 py-3.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1 text-[13px] font-medium text-slate-500">
          {label}
          {hint && <Hint text={hint} />}
        </div>
        {icon && <span className="text-slate-400">{icon}</span>}
      </div>
      <div
        className={cn(
          "num mt-1 text-2xl font-semibold tracking-tight whitespace-nowrap",
          tone === "bad" && "text-red-700",
          tone === "good" && "text-emerald-700",
          tone === "warn" && "text-amber-700",
        )}
      >
        {value}
      </div>
      {sub && <div className="num mt-0.5 text-[13px] text-slate-500">{sub}</div>}
      {progress && (
        <div className="mt-auto pt-2.5">
          <ProgressBar value={progress.value} max={progress.max} tone={progress.value >= progress.max ? "good" : "warn"} label={label} />
        </div>
      )}
    </Card>
  );
}

export function Spinner({ small, className }: { small?: boolean; className?: string }) {
  return (
    <span
      role="status"
      aria-label="Loading"
      className={cn(
        "inline-block shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent opacity-70",
        small ? "h-3.5 w-3.5" : "h-5 w-5 text-brand-600",
        className,
      )}
    />
  );
}

export function PageLoader() {
  return (
    <div className="flex justify-center p-10">
      <Spinner />
    </div>
  );
}

export function EmptyState({ icon, title, children, action }: { icon?: ReactNode; title: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-12 text-center">
      {icon && <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-slate-100 text-slate-500">{icon}</div>}
      <h3 className="text-sm font-semibold text-slate-800">{title}</h3>
      {children && <p className="mt-1 max-w-md text-sm text-slate-500">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Sets the browser tab title so open tabs and history are recognisable. */
export function usePageTitle(title: string) {
  useEffect(() => {
    document.title = title ? `${title} · Finance Reco Hub` : "Finance Reco Hub";
  }, [title]);
}

export type Crumb = { label: string; to?: string };

export function PageHeader({ title, tabTitle, crumbs, badge, description, actions }: {
  title: ReactNode;
  /** Plain-text title for the browser tab; defaults to `title` when that is a string. */
  tabTitle?: string;
  crumbs?: Crumb[];
  badge?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  usePageTitle(tabTitle ?? (typeof title === "string" ? title : ""));
  return (
    <div className="space-y-1.5">
      {crumbs && crumbs.length > 0 && (
        <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-slate-500">
          {crumbs.map((c, i) => (
            <span key={i} className="flex items-center gap-1">
              {i > 0 && <ChevronRight size={12} className="text-slate-400" aria-hidden />}
              {c.to ? (
                <Link to={c.to} className="rounded hover:text-slate-900 hover:underline">
                  {c.label}
                </Link>
              ) : (
                <span aria-current="page" className="text-slate-700">{c.label}</span>
              )}
            </span>
          ))}
        </nav>
      )}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold tracking-tight text-slate-900 sm:text-2xl">{title}</h1>
            {badge}
          </div>
          {description && <div className="mt-1 max-w-3xl text-sm text-slate-500">{description}</div>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange, label }: {
  tabs: { value: T; label: ReactNode; count?: number; attention?: boolean }[];
  value: T;
  onChange: (value: T) => void;
  label: string;
}) {
  return (
    <div role="tablist" aria-label={label} className="flex gap-1 overflow-x-auto border-b border-slate-200 px-3">
      {tabs.map((t) => {
        const active = t.value === value;
        return (
          <button
            key={t.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(t.value)}
            className={cn(
              "-mb-px flex shrink-0 items-center gap-2 border-b-2 px-3 py-2.5 text-sm transition-colors",
              active ? "border-brand-600 font-medium text-brand-700" : "border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900",
            )}
          >
            {t.label}
            {t.count !== undefined && (
              <span
                className={cn(
                  "num rounded-full px-1.5 py-px text-[11px] font-medium",
                  t.attention && t.count > 0 ? "bg-red-100 text-red-700" : active ? "bg-brand-100 text-brand-700" : "bg-slate-100 text-slate-600",
                )}
              >
                {t.count.toLocaleString("en-IN")}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** Previous / next pager used under long tables. */
export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (page: number) => void }) {
  if (pages <= 1) return null;
  return (
    <span className="flex items-center gap-1">
      <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Previous
      </Button>
      <span className="num px-1 text-xs text-slate-500">
        {page} / {pages}
      </span>
      <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Next
      </Button>
    </span>
  );
}

export type CheckItem = { label: ReactNode; ok: boolean; hint?: ReactNode; pending?: boolean };

/** What must be true before an action is allowed, shown so a disabled button never needs guessing. */
export function Checklist({ items, className }: { items: CheckItem[]; className?: string }) {
  return (
    <ul className={cn("space-y-1.5 text-sm", className)}>
      {items.map((item, i) => (
        <li key={i} className="flex items-start gap-2">
          {item.ok ? (
            <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-emerald-600" aria-label="Done" />
          ) : item.pending ? (
            <CircleDashed size={16} className="mt-0.5 shrink-0 text-slate-400" aria-label="Not yet" />
          ) : (
            <XCircle size={16} className="mt-0.5 shrink-0 text-red-500" aria-label="Blocking" />
          )}
          <span className={cn(item.ok ? "text-slate-700" : "text-slate-900")}>
            {item.label}
            {item.hint && <span className="block text-xs text-slate-500">{item.hint}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}
