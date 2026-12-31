import { LogIn, LogOut, Menu, RefreshCw, Shield, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../contexts/AuthContext";
import { CUSTOMER_NAV_PAGES, NAV_PAGES } from "../data/pages";
import type { HealthState } from "../hooks/useHealth";
import { prefetchRoute } from "../lib/routePrefetch";
import { LanguageSelector } from "./LanguageSelector";
import { ModeBadge } from "./ModeBadge";

interface SidebarLayoutProps {
  health: HealthState;
  onOpenAuth: () => void;
  children: ReactNode;
}

export function SidebarLayout({ health, onOpenAuth, children }: SidebarLayoutProps) {
  const { t } = useTranslation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const mobileDrawerRef = useRef<HTMLElement | null>(null);
  const mobileCloseBtnRef = useRef<HTMLButtonElement | null>(null);
  const mobileMenuBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!mobileOpen) return;
    mobileCloseBtnRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMobileOpen(false);
        mobileMenuBtnRef.current?.focus();
        return;
      }
      if (event.key === "Tab" && mobileDrawerRef.current) {
        const focusables = mobileDrawerRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), a[href], select:not([disabled]), [tabindex]:not([tabindex="-1"])',
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (!mobileDrawerRef.current.contains(document.activeElement)) {
          event.preventDefault();
          first.focus();
        } else if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    const mq =
      typeof window.matchMedia === "function"
        ? window.matchMedia("(min-width: 1024px)")
        : null;
    const onResize = () => {
      if (mq?.matches) setMobileOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    mq?.addEventListener("change", onResize);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      mq?.removeEventListener("change", onResize);
    };
  }, [mobileOpen]);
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
    role === "customer" || isOnCustomerRoute || !auth.accessToken || !canAccessLab;
  const allPages = [...CUSTOMER_NAV_PAGES, ...NAV_PAGES];
  const activePage =
    allPages.find(
      (page) =>
        page.path === location.pathname ||
        (page.path === "/my-runs" && location.pathname.startsWith("/my-runs/")) ||
        (page.path === "/lab-runs" && location.pathname.startsWith("/lab-runs/")),
    ) ?? (showCustomerSidebar ? CUSTOMER_NAV_PAGES[0] : NAV_PAGES[0]);

  const workspaceLabel = showCustomerSidebar ? t("app.customer") : t("app.lab");
  const userName =
    auth.profile?.display_name?.trim() || auth.profile?.email?.split("@")[0] || t("app.account");
  const userInitial = userName.charAt(0).toUpperCase() || "A";

  const groupLabel = (rawGroup: string): string => {
    if (rawGroup === "Start") return t("navGroups.start");
    if (rawGroup === "Review & Help") return t("navGroups.reviewAndHelp");
    if (rawGroup === "Inspect & Govern") return t("navGroups.inspectAndGovern");
    return rawGroup;
  };
  const roleLabel = (rawRole: string | null): string => {
    if (!rawRole) return t("app.member");
    return t(`roles.${rawRole}`, { defaultValue: rawRole });
  };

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
      <div className="space-y-5">
        {groups.map((grp, groupIdx) => (
          <div key={grp.name}>
            {groupIdx > 0 ? <div className="mb-4 border-t border-border-subtle/70" /> : null}
            <div className="mb-1.5 px-3 font-heading text-[10px] font-semibold tracking-[0.14em] text-text-muted uppercase">
              {groupLabel(grp.name)}
            </div>
            <div className="space-y-1">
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
                        "ag-btn-press group relative flex min-h-[2.25rem] items-center gap-3 rounded-lg border px-3 py-2 text-[13px] font-medium transition-colors",
                        isActive
                          ? "border-border-strong bg-gold/[0.09] text-gold-soft"
                          : "border-transparent text-text-secondary hover:bg-surface-primary hover:text-ivory",
                      ].join(" ")
                    }
                  >
                    {({ isActive }) => (
                      <>
                        {isActive ? (
                          <span
                            aria-hidden="true"
                            className="absolute top-1.5 bottom-1.5 left-0 w-[2px] rounded-full bg-gold"
                          />
                        ) : null}
                        <Icon
                          className={`h-4 w-4 shrink-0 transition-colors ${
                            isActive
                              ? "text-gold"
                              : "text-text-muted group-hover:text-text-secondary"
                          }`}
                          strokeWidth={1.75}
                          aria-hidden="true"
                        />
                        <span className="min-w-0 break-words leading-snug">
                          {t(`nav.${page.id}.label`, { defaultValue: page.label })}
                        </span>
                      </>
                    )}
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
    if (!auth.accessToken || !canSwitchToCustomer) {
      return null;
    }
    return (
      <div className="mb-5 grid grid-cols-2 gap-1 rounded-lg border border-border-subtle bg-obsidian p-1 text-xs">
        <button
          type="button"
          onClick={() => {
            navigate("/workspace");
            if (closeOnClick) setMobileOpen(false);
          }}
          className={`rounded-md px-2.5 py-1.5 font-heading text-[11px] font-semibold tracking-wide transition-colors ${
            showCustomerSidebar
              ? "border border-border-strong bg-surface-primary text-gold-soft"
              : "border border-transparent text-text-muted hover:text-ivory"
          }`}
        >
          {t("app.customer")}
        </button>
        <button
          type="button"
          onClick={() => {
            navigate("/");
            if (closeOnClick) setMobileOpen(false);
          }}
          className={`rounded-md px-2.5 py-1.5 font-heading text-[11px] font-semibold tracking-wide transition-colors ${
            !showCustomerSidebar
              ? "border border-border-strong bg-surface-primary text-gold-soft"
              : "border border-transparent text-text-muted hover:text-ivory"
          }`}
        >
          {t("app.lab")}
        </button>
      </div>
    );
  };

  const renderNavLinks = (closeOnClick: boolean) => (
    <nav className="flex-1 overflow-y-auto px-3 py-4" aria-label={t("header.primaryNav")}>
      {renderModeSwitcher(closeOnClick)}
      {showCustomerSidebar
        ? renderGroupedPages(CUSTOMER_NAV_PAGES, closeOnClick)
        : renderGroupedPages(visibleLabPages, closeOnClick)}
    </nav>
  );

  const renderFooter = () => (
    <div className="border-t border-border-subtle bg-obsidian/40 p-4 text-xs">
      {auth.accessToken && auth.profile ? (
        <div className="mb-3 flex items-center gap-2.5 rounded-lg border border-border-subtle bg-surface-primary px-2.5 py-2">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-border-strong bg-surface-secondary font-heading text-xs font-semibold text-gold-soft">
            {userInitial}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-medium text-ivory">{userName}</div>
            <div className="truncate text-[10px] text-text-muted capitalize">
              {roleLabel(role)}
            </div>
          </div>
        </div>
      ) : null}
      <div className="space-y-1.5 text-[11px] text-text-muted">
        <div className="flex items-center justify-between">
          <span>{t("app.platform")}</span>
          <span className="font-mono text-[10px] text-text-secondary">v1.0</span>
        </div>
        <div className="flex items-center justify-between">
          <span>{t("app.apiStatus")}</span>
          {health.status === "ok" ? (
            <span className="inline-flex items-center gap-1.5 font-medium text-success">
              <span className="h-1.5 w-1.5 rounded-full bg-success" aria-hidden="true" />
              {t("app.connected")}
            </span>
          ) : health.status === "loading" ? (
            <span className="font-medium text-info">{t("app.checking")}</span>
          ) : (
            <span className="inline-flex items-center gap-1.5 font-medium text-error">
              <span className="h-1.5 w-1.5 rounded-full bg-error" aria-hidden="true" />
              {t("app.unreachable")}
            </span>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-obsidian text-ivory">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:border focus:border-gold focus:bg-obsidian-secondary focus:px-4 focus:py-2 focus:text-xs focus:font-semibold focus:text-gold-soft"
      >
        {t("header.skipToContent")}
      </a>
      {/* Desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-r border-border-subtle bg-obsidian-secondary lg:flex">
        <div className="flex h-16 items-center gap-3 border-b border-border-subtle px-5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-border-strong bg-surface-primary text-gold">
            <Shield className="h-4.5 w-4.5" strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <div className="truncate font-display text-[19px] leading-tight tracking-normal text-ivory">
              AgentGuard
            </div>
            <div className="truncate font-heading text-[9.5px] font-semibold tracking-[0.18em] text-text-muted uppercase">
              {t("app.subtitle")}
            </div>
          </div>
        </div>
        {renderNavLinks(false)}
        {renderFooter()}
      </aside>

      {/* Mobile drawer */}
      {mobileOpen ? (
        <div
          className="fixed inset-0 z-50 flex lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label={t("header.primaryNav")}
        >
          <div
            className="fixed inset-0 bg-black/75 transition-opacity"
            aria-hidden="true"
            onClick={() => setMobileOpen(false)}
          />
          <aside
            ref={mobileDrawerRef}
            className="relative z-10 flex w-72 flex-col border-r border-border-subtle bg-obsidian-secondary"
          >
            <div className="flex h-16 items-center justify-between border-b border-border-subtle px-5">
              <div className="flex items-center gap-2.5">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-border-strong bg-surface-primary text-gold">
                  <Shield className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                </div>
                <span className="font-display text-lg text-ivory">AgentGuard</span>
              </div>
              <button
                ref={mobileCloseBtnRef}
                type="button"
                onClick={() => {
                  setMobileOpen(false);
                  mobileMenuBtnRef.current?.focus();
                }}
                className="rounded-lg p-1.5 text-text-secondary hover:bg-surface-primary hover:text-ivory"
                aria-label={t("header.closeMenu")}
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            {renderNavLinks(true)}
            {renderFooter()}
          </aside>
        </div>
      ) : null}

      {/* Main content area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex min-h-16 flex-wrap items-center justify-between gap-3 border-b border-border-subtle bg-obsidian-secondary/95 px-4 py-3 backdrop-blur-sm sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <button
              ref={mobileMenuBtnRef}
              type="button"
              onClick={() => setMobileOpen(true)}
              className="ag-btn-secondary rounded-lg p-2 lg:hidden"
              aria-label={t("header.openMenu")}
            >
              <Menu className="h-4.5 w-4.5" aria-hidden="true" />
            </button>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 font-heading text-[10px] font-semibold tracking-[0.14em] text-text-muted uppercase">
                <span>{workspaceLabel}</span>
                <span aria-hidden="true" className="text-border-strong">
                  /
                </span>
                <span className="truncate text-gold-soft">
                  {t(`nav.${activePage.id}.shortTitle`, { defaultValue: activePage.shortTitle })}
                </span>
              </div>
              <h1 className="break-words font-heading text-lg font-semibold leading-snug tracking-tight text-ivory sm:text-[19px]">
                {t(`nav.${activePage.id}.label`, { defaultValue: activePage.label })}
              </h1>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <LanguageSelector compact />
            {health.data?.local_only_mode ? (
              <span className="rounded-full border border-border-strong bg-surface-primary px-2.5 py-1 text-[11px] font-medium text-gold-soft">
                {t("app.localOnly")}
              </span>
            ) : null}
            {health.data?.kill_switch_active ? (
              <span className="rounded-full border border-error/60 bg-error/15 px-2.5 py-1 text-[11px] font-semibold tracking-wide text-ivory uppercase">
                {t("app.killSwitchOn")}
              </span>
            ) : null}
            <ModeBadge
              mode={health.data?.mode ?? null}
              offline={health.status === "error" || health.status === "loading"}
            />
            <button
              type="button"
              onClick={health.refresh}
              className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
              aria-label={t("header.refreshAria")}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 text-text-secondary ${health.status === "loading" ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              <span className="hidden sm:inline">{t("header.refresh")}</span>
            </button>
            {auth.profile && auth.profile.memberships.length > 1 ? (
              <select
                aria-label={t("header.selectOrg")}
                value={auth.selectedOrg?.org_id ?? ""}
                onChange={(e) => auth.setSelectedOrgId(e.target.value)}
                className="ag-input rounded-lg px-2.5 py-1.5 text-xs"
              >
                {auth.profile.memberships.map((m) => (
                  <option key={m.org_id} value={m.org_id}>
                    {m.org_name} ({roleLabel(m.role)})
                  </option>
                ))}
              </select>
            ) : null}
            {auth.accessToken ? (
              <button
                type="button"
                onClick={() => void auth.signOut()}
                className="ag-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
              >
                <LogOut className="h-3.5 w-3.5 text-text-secondary" aria-hidden="true" />
                {t("header.signOut")}
              </button>
            ) : (
              <button
                type="button"
                onClick={onOpenAuth}
                className="ag-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs"
              >
                <LogIn className="h-3.5 w-3.5" aria-hidden="true" />
                {t("header.signIn")}
              </button>
            )}
          </div>
        </header>

        <main
          id="main-content"
          tabIndex={-1}
          key={location.pathname}
          className="animate-page-enter mx-auto w-full max-w-7xl flex-1 p-4 focus:outline-none sm:p-6 lg:p-8"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
