import { ArrowLeftRight, Banknote, BookCopy, CalendarCheck, FileBarChart2, FileStack, History, House, KeyRound, ListFilter, LogOut, Menu, Scale, SlidersHorizontal, Users, X, type LucideIcon } from "lucide-react";
import { Component, useEffect, useState, type ReactNode } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";

import { CHANGE_PASSWORD, isSuperAdmin, useLogout, useUser } from "../auth";
import { Alert, Button, cn } from "./ui";

type NavItem = { to: string; label: string; icon: LucideIcon; match: (path: string) => boolean };
const groups: { title: string; items: NavItem[]; superAdminOnly?: boolean }[] = [
  {
    title: "",
    items: [{ to: "/", label: "Home", icon: House, match: (p) => p === "/" }],
  },
  {
    title: "Revenue reco",
    items: [
      { to: "/revenue/close", label: "Revenue close · by month", icon: CalendarCheck, match: (p) => p.startsWith("/revenue/close") },
      { to: "/revenue", label: "Stage 1 · OBR vs EMSIS", icon: FileBarChart2, match: (p) => p === "/revenue" || p === "/new" || p.startsWith("/runs/") },
      { to: "/revenue/stage2", label: "Stage 2 · EMSIS vs SAP", icon: Scale,
        match: (p) => p.startsWith("/revenue/stage2") && p !== "/revenue/stage2/masters" },
      { to: "/revenue/stage3", label: "Stage 3 · Manual entries", icon: FileStack, match: (p) => p.startsWith("/revenue/stage3") },
      { to: "/rules", label: "Exclusion rules", icon: ListFilter, match: (p) => p === "/rules" },
      { to: "/revenue/stage2/masters", label: "Revenue masters", icon: BookCopy, match: (p) => p === "/revenue/stage2/masters" },
    ],
  },
  {
    title: "Bank reco",
    items: [
      { to: "/bank", label: "Reconciliations", icon: Banknote, match: (p) => p === "/bank" || p === "/bank/new" || p.startsWith("/bank/runs/") },
      { to: "/bank/register", label: "Open items register", icon: History, match: (p) => p === "/bank/register" },
      { to: "/bank/cms/runs", label: "Bank/SAP vs CMS reco", icon: ArrowLeftRight, match: (p) => p.startsWith("/bank/cms") },
      { to: "/bank/settings", label: "Matching settings", icon: SlidersHorizontal, match: (p) => p === "/bank/settings" },
    ],
  },
  {
    title: "Admin",
    superAdminOnly: true,
    items: [{ to: "/admin/users", label: "Users", icon: Users, match: (p) => p === "/admin/users" }],
  },
];

const roleLabel = { maker: "Maker", checker: "Checker", admin: "Admin", superadmin: "Super admin" } as const;

/** ENIL logo with the app name: stacked on the dark menu, side by side on the white phone bar. */
function Logo({ dark }: { dark?: boolean }) {
  if (dark)
    return (
      <Link to="/" className="block rounded-md" aria-label="Finance Reco Hub home">
        <img src="/brand/enil-logo-white.png" alt="ENIL · Entertainment Network (India) Ltd." className="h-12 w-auto" />
        <div className="mt-4 border-t border-white/10 pt-3 leading-tight">
          <div className="text-sm font-semibold text-white">Finance Reco Hub</div>
          <div className="text-[11px] text-slate-400">Finance · internal</div>
        </div>
      </Link>
    );
  return (
    <Link to="/" className="flex items-center gap-3 rounded-md" aria-label="Finance Reco Hub home">
      <img src="/brand/enil-logo.png" alt="ENIL · Entertainment Network (India) Ltd." className="h-8 w-auto" />
      <span className="h-7 w-px bg-slate-200" aria-hidden />
      <div className={cn("leading-tight")}>
        <div className="text-sm font-semibold text-slate-900">Finance Reco Hub</div>
        <div className="text-[11px] text-slate-500">Finance · internal</div>
      </div>
    </Link>
  );
}

function Nav({ onNavigate }: { onNavigate?: () => void }) {
  const { pathname } = useLocation();
  const user = useUser();
  return (
    <nav aria-label="Modules" className="space-y-5">
      {groups.filter((g) => !g.superAdminOnly || isSuperAdmin(user)).map((g) => (
        <div key={g.title || "home"}>
          {g.title && <div className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">{g.title}</div>}
          <ul className="space-y-0.5">
            {g.items.map((item) => {
              const active = item.match(pathname);
              const Icon = item.icon;
              return (
                <li key={item.to}>
                  <Link
                    to={item.to}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "flex items-center gap-2.5 rounded-md px-3 py-2 text-sm transition-colors",
                      active ? "bg-white/10 font-medium text-white" : "text-slate-300 hover:bg-white/5 hover:text-white",
                    )}
                  >
                    <Icon size={16} className={active ? "text-brand-200" : "text-slate-400"} aria-hidden />
                    {item.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function UserBox() {
  const user = useUser();
  const logout = useLogout();
  const initials = user.display_name
    .replace(/\(.*\)/, "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
  return (
    <div className="flex items-center gap-2.5 rounded-lg bg-white/5 p-2.5">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-slate-700 text-xs font-semibold text-white">{initials}</div>
      <div className="min-w-0 flex-1 leading-tight">
        <div className="truncate text-sm font-medium text-white" title={user.display_name}>{user.display_name}</div>
        <div className="text-xs text-slate-400">{roleLabel[user.role]}</div>
      </div>
      <Link to={CHANGE_PASSWORD} className="rounded-md p-2 text-slate-400 hover:bg-white/10 hover:text-white" title="Change password" aria-label="Change password">
        <KeyRound size={16} />
      </Link>
      <button onClick={logout} className="rounded-md p-2 text-slate-400 hover:bg-white/10 hover:text-white" title="Sign out" aria-label="Sign out">
        <LogOut size={16} />
      </button>
    </div>
  );
}

/** Catches a crash in one page so the menu stays usable. */
class PageErrorBoundary extends Component<{ children: ReactNode; resetKey: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidUpdate(prev: { resetKey: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="space-y-3">
        <Alert level="error" title="This page could not be shown">
          {this.state.error.message}
        </Alert>
        <Button variant="secondary" onClick={() => window.location.reload()}>
          Reload the page
        </Button>
      </div>
    );
  }
}

export function Layout() {
  const { pathname } = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  // Braces matter: effects must not return a value (newer browsers' scrollTo returns a Promise).
  useEffect(() => {
    setMenuOpen(false);
  }, [pathname]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  return (
    <div className="min-h-screen lg:pl-60">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:shadow">
        Skip to content
      </a>

      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 flex-col bg-slate-900 px-3 py-4 lg:flex">
        <div className="px-2 pb-6">
          <Logo dark />
        </div>
        <div className="flex-1 overflow-y-auto">
          <Nav />
        </div>
        <UserBox />
      </aside>

      {/* Mobile / tablet top bar */}
      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white/95 px-4 py-2.5 backdrop-blur lg:hidden">
        <Logo />
        <button
          onClick={() => setMenuOpen(true)}
          className="rounded-md p-2 text-slate-600 hover:bg-slate-100"
          aria-label="Open menu"
          aria-expanded={menuOpen}
        >
          <Menu size={20} />
        </button>
      </header>
      {menuOpen && (
        <div className="animate-fade-in fixed inset-0 z-40 bg-slate-900/40 lg:hidden" onClick={() => setMenuOpen(false)}>
          <div className="flex h-full w-72 max-w-[85vw] flex-col bg-slate-900 px-3 py-4 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between px-2 pb-6">
              <Logo dark />
              <button onClick={() => setMenuOpen(false)} className="rounded-md p-2 text-slate-400 hover:bg-white/10 hover:text-white" aria-label="Close menu">
                <X size={18} />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto">
              <Nav onNavigate={() => setMenuOpen(false)} />
            </div>
            <UserBox />
          </div>
        </div>
      )}

      <main id="main" className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <PageErrorBoundary resetKey={pathname}>
          <Outlet />
        </PageErrorBoundary>
      </main>
    </div>
  );
}
