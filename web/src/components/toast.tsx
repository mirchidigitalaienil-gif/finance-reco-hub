import { CheckCircle2, X, XCircle } from "lucide-react";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

import { cn } from "./ui";

type Toast = { id: number; message: ReactNode; level: "ok" | "error" };
const ToastContext = createContext<(message: ReactNode, level?: Toast["level"]) => void>(() => {});

/** Short-lived confirmation ("Review saved", "Run approved") in the corner of the screen. */
export const useToast = () => useContext(ToastContext);

let nextId = 1;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const dismiss = useCallback((id: number) => setToasts((all) => all.filter((t) => t.id !== id)), []);
  const show = useCallback(
    (message: ReactNode, level: Toast["level"] = "ok") => {
      const id = nextId++;
      setToasts((all) => [...all.slice(-2), { id, message, level }]);
      window.setTimeout(() => dismiss(id), level === "error" ? 7000 : 3500);
    },
    [dismiss],
  );
  return (
    <ToastContext.Provider value={show}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed inset-x-0 top-4 z-50 flex flex-col items-center gap-2 px-4 sm:items-end sm:pr-6">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={cn(
              "animate-toast-in pointer-events-auto flex max-w-sm items-start gap-2.5 rounded-lg px-3.5 py-2.5 text-sm text-white shadow-lg",
              t.level === "ok" ? "bg-slate-900" : "bg-red-700",
            )}
          >
            {t.level === "ok" ? <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-emerald-400" /> : <XCircle size={16} className="mt-0.5 shrink-0" />}
            <span className="min-w-0 flex-1">{t.message}</span>
            <button onClick={() => dismiss(t.id)} className="-mr-1 rounded p-0.5 text-white/70 hover:text-white" aria-label="Dismiss">
              <X size={14} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
