import { X } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";

/** Side panel for one item: closes on Esc or a click outside, keeps focus inside while open. */
export function Drawer({ title, subtitle, onClose, children, footer, headerExtra }: {
  title: ReactNode;
  subtitle?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  /** Sticky bottom bar, e.g. Save / Next. */
  footer?: ReactNode;
  headerExtra?: ReactNode;
}) {
  const panel = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close.current();
      if (e.key !== "Tab" || !panel.current) return;
      const focusable = panel.current.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
      );
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      previous?.focus?.();
    };
  }, []);

  return (
    <div className="animate-fade-in fixed inset-0 z-40 flex justify-end bg-slate-900/40" onClick={onClose}>
      <aside
        ref={panel}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        className="animate-drawer-in flex h-full w-full max-w-3xl flex-col bg-white shadow-2xl outline-none"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-5 py-3">
          <div className="min-w-0">
            {subtitle && <div className="text-xs text-slate-500">{subtitle}</div>}
            <div className="flex flex-wrap items-center gap-2 text-lg font-semibold">{title}</div>
          </div>
          <div className="flex items-center gap-1">
            {headerExtra}
            <button onClick={onClose} className="rounded-md p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900" aria-label="Close (Esc)" title="Close (Esc)">
              <X size={18} />
            </button>
          </div>
        </div>
        <div className="flex-1 space-y-5 overflow-y-auto p-5">{children}</div>
        {footer && <div className="border-t border-slate-200 bg-slate-50 px-5 py-3">{footer}</div>}
      </aside>
    </div>
  );
}
