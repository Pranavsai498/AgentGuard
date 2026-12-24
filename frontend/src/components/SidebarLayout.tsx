import { LogIn, LogOut, Menu, RefreshCw, Shield, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { CUSTOMER_NAV_PAGES, NAV_PAGES } from "../data/pages";
import type { HealthState } from "../hooks/useHealth";
import { prefetchRoute } from "../lib/routePrefetch";
import { ModeBadge } from "./ModeBadge";

interface SidebarLayoutProps {
  health: HealthState;
  onOpenAuth: () => void;
  children: ReactNode;
}

export function SidebarLayout({ health, onOpenAuth, children }: SidebarLayoutProps) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const auth = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const role = auth.selectedOrg?.role ?? null;
  const isOnCustomerRoute = CUSTOMER_NAV_PAGES.some(
    (p) => location.pathname === p.path || location.pathname.startsWith("/my-runs/"),
  );
  const canAccessLab = role === "admin" || role === "analyst" || role === "viewer";
  const canSwitchToCustomer = role === "admin" || role === "analyst";
  const visibleLabPages =
    role === "viewer" ? NAV_PAGES.filter((p) => p.path !== "/audit-logs") : NAV_PAGES;
  const showCustomerSidebar =
    role === "customer" || isOnCustomerRoute || (Boolean(auth.accessToken) && !canAccessLab);
  const allPages = [...CUSTOMER_NAV_PAGES, ...NAV_PAGES];
  const activePage =
    allPages.find(
      (page) =>
        page.path === location.pathname ||
        (page.path === "/my-runs" && location.pathname.startsWith("/my-runs/")) ||
        (page.path === "/lab-runs" && location.pathname.startsWith("/lab-runs/")),
    ) ?? (showCustomerSidebar ? CUSTOMER_NAV_PAGES[0] : NAV_PAGES[0]);

  const renderGroupedPages = (pages: typeof NAV_PAGES, closeOnClick: boolean) => {
    const groups: Array<{ name: string; items: typeof NAV_PAGES }> = [];
    for (const page of pages) {
      const existing = groups.find((g) => g.name === page.group);
      if (existing) {
        existing.items.push(page);
      } else {
        groups.push({ name: page.group, items: [page] });
      }
    }
    return (
      <div className="space-y-4">
        {groups.map((grp) => (
          <div key={grp.name}>
            <div className="mb-1 px-3 text-[10px] font-semibold tracking-wider text-slate-400 uppercase">
              {grp.name}
            </div>
            <div className="space-y-0.5">
              {grp.items.map((page) => {
                const Icon = page.icon;
                return (
                  <NavLink
                    key={page.id}
                    to={page.path}
                    end={page.path === "/" || page.path === "/workspace"}
                    onMouseEnter={() => prefetchRoute(page.path)}
                    onFocus={() => prefetchRoute(page.path)}
                    onClick={() => {
                      if (closeOnClick) setMobileOpen(false);
                    }}
                    className={({ isActive }) =>
                      [
                        "ag-btn-press flex items-center gap-2.5 rounded-lg border px-3 py-1.5 text-sm font-medium",
                        isActive
                          ? "border-teal-accent/40 bg-teal-accent/15 text-teal-200 shadow-sm"
                          : "border-transparent text-slate-300 hover:border-border-subtle hover:bg-navy-800/80 hover:text-white",
                      ].join(" ")
                    }
                  >
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">{page.label}</span>
                  </NavLink>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    );
  };

  const renderModeSwitcher = (closeOnClick: boolean) => {
    // Never show the Lab/Customer switcher to customer or viewer accounts (viewers get 403 on customer endpoints).
    if (!canSwitchToCustomer && Boolean(auth.accessToken)) {
      return null;
    }
    if (role === "customer") {
      return null;
    }
    return (
      <div className="mb-3 grid grid-cols-2 gap-1 rounded-lg border border-border-subtle bg-navy-950 p-1 text-xs">
        <button
          type="button"
          onClick={() => {
            navigate("/workspace");
            if (closeOnClick) setMobileOpen(false);
          }}
          className={`rounded-md px-2.5 py-1.5 font-semibold transition ${
            showCustomerSidebar
              ? "bg-teal-accent/20 text-teal-200 shadow-sm"
              : "text-slate-400 hover:text-white"
          }`}
        >
          Customer
        </button>
        <button
          type="button"
          onClick={() => {
            navigate("/");
            if (closeOnClick) setMobileOpen(false);
          }}
          className={`rounded-md px-2.5 py-1.5 font-semibold transition ${
            !showCustomerSidebar
              ? "bg-blue-accent/20 text-sky-200 shadow-sm"
              : "text-slate-400 hover:text-white"
          }`}
        >
          Lab
        </button>
      </div>
    );
  };

  const renderNavLinks = (closeOnClick: boolean) => (
    <nav className="flex-1 overflow-y-auto px-3 py-3" aria-label="Primary navigation">
      {renderModeSwitcher(closeOnClick)}
      {showCustomerSidebar
        ? renderGroupedPages(CUSTOMER_NAV_PAGES, closeOnClick)
        : renderGroupedPages(visibleLabPages, closeOnClick)}
    </nav>
  );

  return (
    <div className="flex min-h-screen bg-navy-950 text-slate-100">
      {/* Desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-r border-border-subtle bg-navy-900/94 backdrop-blur-sm lg:flex">
        <div className="flex h-16 items-center gap-3 border-b border-border-subtle px-5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-teal-accent/40 bg-teal-accent/15 text-teal-accent">
            <Shield className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-base font-bold tracking-tight text-white">AgentGuard</div>
            <div className="truncate text-[11px] font-medium tracking-wider text-slate-400 uppercase">
              Resilience Platform
            </div>
          </div>
        </div>
        {renderNavLinks(false)}
        <div className="border-t border-border-subtle p-4 text-xs text-slate-400">
          {role ? (
            <div className="mb-2 flex items-center justify-between">
              <span>Role</span>
              <span className="rounded bg-navy-850 px-2 py-0.5 font-medium text-teal-200 capitalize">
                {role}
              </span>
            </div>
          ) : null}
          <div className="flex items-center justify-between">
            <span>Build Stage</span>
            <span className="rounded bg-status-healed/15 px-2 py-0.5 font-medium text-emerald-300">
              v1.0 · Complete
            </span>
          </div>
          <div className="mt-2 flex items-center justify-between">
            <span>API Status</span>
            {health.status === "ok" ? (
              <span className="font-medium text-emerald-400">Connected</span>
            ) : health.status === "loading" ? (
              <span className="font-medium text-sky-300">Checking...</span>
            ) : (
              <span className="font-medium text-red-400">Unreachable</span>
            )}
          </div>
        </div>
      </aside>

      {/* Mobile drawer */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/70"
            aria-hidden="true"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 flex w-72 flex-col border-r border-border-subtle bg-navy-900">
            <div className="flex h-16 items-center justify-between border-b border-border-subtle px-5">
              <div className="flex items-center gap-2.5">
                <Shield className="h-5 w-5 text-teal-accent" aria-hidden="true" />
                <span className="text-base font-bold text-white">AgentGuard</span>
              </div>
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                className="rounded-lg p-1.5 text-slate-300 hover:bg-navy-800 hover:text-white"
                aria-label="Close navigation menu"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            {renderNavLinks(true)}
          </aside>
        </div>
      ) : null}

      {/* Main content area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex min-h-16 flex-wrap items-center justify-between gap-3 border-b border-border-subtle bg-navy-900/92 px-4 py-3 shadow-md shadow-black/25 backdrop-blur-sm sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-border-subtle bg-navy-850 p-2 text-slate-200 hover:bg-navy-800 lg:hidden"
              aria-label="Open navigation menu"
            >
              <Menu className="h-5 w-5" aria-hidden="true" />
            </button>
            <div>
              <h1 className="text-lg font-semibold tracking-tight text-white sm:text-xl">
                {activePage.label}
              </h1>
              <p className="hidden text-xs text-slate-400 sm:block">{activePage.description}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {health.data?.local_only_mode ? (
              <span className="rounded-full border border-teal-accent/40 bg-teal-accent/10 px-2.5 py-1 text-xs font-medium text-teal-300">
                Local-Only
              </span>
            ) : null}
            {health.data?.kill_switch_active ? (
              <span className="rounded-full border border-status-tainted/50 bg-status-tainted/15 px-2.5 py-1 text-xs font-semibold text-red-300 uppercase">
                Kill Switch On
              </span>
            ) : null}
            <ModeBadge
              mode={health.data?.mode ?? null}
              offline={health.status === "error" || health.status === "loading"}
            />
            <button
              type="button"
              onClick={health.refresh}
              className="ag-btn-press inline-flex items-center gap-1.5 rounded-lg border border-border-subtle bg-navy-850 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-blue-accent/50 hover:bg-navy-800 focus:outline-none focus:ring-2 focus:ring-blue-accent"
              aria-label="Refresh backend health status"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${health.status === "loading" ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              Refresh
            </button>
            {auth.profile && auth.profile.memberships.length > 1 ? (
              <select
                aria-label="Select organization"
                value={auth.selectedOrg?.org_id ?? ""}
                onChange={(e) => auth.setSelectedOrgId(e.target.value)}
                className="rounded-lg border border-border-subtle bg-navy-850 px-2.5 py-1.5 text-xs text-slate-200 focus:border-teal-accent focus:outline-none"
              >
                {auth.profile.memberships.map((m) => (
                  <option key={m.org_id} value={m.org_id}>
                    {m.org_name} ({m.role})
                  </option>
                ))}
              </select>
            ) : null}
            {auth.accessToken ? (
              <button
                type="button"
                onClick={() => void auth.signOut()}
                className="ag-btn-press inline-flex items-center gap-1.5 rounded-lg border border-border-subtle bg-navy-850 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-status-tainted/50 hover:text-red-200"
              >
                <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                Sign Out
              </button>
            ) : (
              <button
                type="button"
                onClick={onOpenAuth}
                className="ag-btn-press inline-flex items-center gap-1.5 rounded-lg border border-teal-accent/50 bg-teal-accent/15 px-3 py-1.5 text-xs font-semibold text-teal-200 hover:bg-teal-accent/25"
              >
                <LogIn className="h-3.5 w-3.5" aria-hidden="true" />
                Sign In
              </button>
            )}
          </div>
        </header>

        <main
          key={location.pathname}
          className="animate-page-enter mx-auto w-full max-w-7xl flex-1 p-4 sm:p-6 lg:p-8"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
