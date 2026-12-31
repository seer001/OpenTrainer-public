import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type KeyboardEvent as ReactKeyboardEvent, useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";

import { NAV_GROUPS, NAV_ITEMS } from "../../app/navigation";
import { getDisplayPreference, putDisplayPreference } from "../../api/client";
import { useFavorites } from "../../api/queries";
import { Button } from "../ui";
import { GlobalSearch } from "./GlobalSearch";
import { SyncFreshness } from "./SyncFreshness";
import { useTheme } from "../../theme/useTheme";

type NavigationProps = {
  favorites: string[];
  onNavigate: () => void;
  toggleFavorite: (id: string) => void;
};

function Navigation({ favorites, onNavigate, toggleFavorite }: NavigationProps) {
  return (
    <div className="sidebar-scroll">
      {NAV_GROUPS.map((group) => {
        const items = NAV_ITEMS.filter((item) => item.group === group.id);
        return (
          <section key={group.id} className="nav-group">
            <h2>{group.label}</h2>
            {items.map((item) => (
              <div className="nav-item-row" key={item.id}>
                <NavLink to={item.path} end={item.path === "/"} onClick={onNavigate}>
                  <span className="nav-icon" aria-hidden="true">{item.icon}</span>
                  <span>{item.label}</span>
                </NavLink>
                <button
                  type="button"
                  className={`favorite-button ${favorites.includes(item.id) ? "is-favorite" : ""}`}
                  aria-label={`${favorites.includes(item.id) ? "移除" : "加入"}最愛：${item.label}`}
                  onClick={() => toggleFavorite(item.id)}
                >
                  {favorites.includes(item.id) ? "★" : "☆"}
                </button>
              </div>
            ))}
          </section>
        );
      })}
    </div>
  );
}

const DRAWER_FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function AppShell() {
  const location = useLocation();
  const [drawerSession, setDrawerSession] = useState<{ id: number; locationKey: string } | null>(null);
  const nextDrawerSession = useRef(0);
  const drawerRef = useRef<HTMLElement>(null);
  const drawerCloseRef = useRef<HTMLButtonElement>(null);
  const lastDrawerTriggerRef = useRef<HTMLButtonElement>(null);
  const wasDrawerOpen = useRef(false);
  const { favorites, toggleFavorite } = useFavorites();
  const { theme, setTheme } = useTheme();
  const queryClient = useQueryClient();
  const displayPreference = useQuery({
    queryKey: ["preference", "display"],
    queryFn: ({ signal }) => getDisplayPreference(signal),
    retry: false,
  });
  const saveDisplayPreference = useMutation({
    mutationFn: putDisplayPreference,
    onSuccess: (value) => queryClient.setQueryData(["preference", "display"], value),
    onError: () => {
      const serverTheme = displayPreference.data?.value.theme;
      if (serverTheme === "light" || serverTheme === "dark") setTheme(serverTheme);
    },
  });
  const drawerOpen = drawerSession !== null && drawerSession.locationKey === location.key;

  useEffect(() => {
    const preference = displayPreference.data?.value;
    if (!preference) return;
    const resolvedTheme = preference.theme === "system"
      ? window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark"
      : preference.theme;
    setTheme(resolvedTheme);
    document.documentElement.dataset.density = preference.density;
  }, [displayPreference.data, setTheme]);

  function toggleTheme() {
    const preference = displayPreference.data?.value;
    if (!preference || saveDisplayPreference.isPending) return;
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    saveDisplayPreference.mutate({ ...preference, theme: next });
  }

  function openDrawer(trigger: HTMLButtonElement) {
    const id = nextDrawerSession.current + 1;
    nextDrawerSession.current = id;
    lastDrawerTriggerRef.current = trigger;
    setDrawerSession({ id, locationKey: location.key });
  }

  function closeDrawer() {
    setDrawerSession(null);
  }

  function toggleDrawer(trigger: HTMLButtonElement) {
    if (drawerOpen) closeDrawer();
    else openDrawer(trigger);
  }

  function trapDrawerFocus(event: ReactKeyboardEvent<HTMLElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      closeDrawer();
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = Array.from(drawerRef.current?.querySelectorAll<HTMLElement>(DRAWER_FOCUSABLE) ?? [])
      .filter((element) => !element.hasAttribute("disabled") && element.getAttribute("aria-hidden") !== "true");
    if (!focusable.length) {
      event.preventDefault();
      return;
    }
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && (document.activeElement === first || !drawerRef.current?.contains(document.activeElement))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  useEffect(() => {
    if (drawerOpen) {
      wasDrawerOpen.current = true;
      drawerCloseRef.current?.focus();
      const closeOnEscape = (event: KeyboardEvent) => {
        if (event.key === "Escape") {
          event.preventDefault();
          closeDrawer();
        }
      };
      document.addEventListener("keydown", closeOnEscape);
      return () => document.removeEventListener("keydown", closeOnEscape);
    }
    if (wasDrawerOpen.current) {
      wasDrawerOpen.current = false;
      lastDrawerTriggerRef.current?.focus();
    }
  }, [drawerOpen]);

  return (
    <div className="shell">
      <header className="shell-topbar" inert={drawerOpen || undefined}>
        <Button
          className="menu-toggle"
          variant="ghost"
          aria-label={drawerOpen ? "關閉導覽" : "開啟導覽"}
          aria-expanded={drawerOpen}
          aria-controls="mobile-navigation-drawer"
          onClick={(event) => toggleDrawer(event.currentTarget)}
        >
          ☰
        </Button>
        <NavLink className="brand" to="/" onClick={closeDrawer}>
          <span className="brand-mark" aria-hidden="true">↗</span>
          <span>OpenTrainer</span>
        </NavLink>
        <GlobalSearch />
        <div className="topbar-actions">
          <SyncFreshness />
          <Button
            variant="ghost"
            onClick={toggleTheme}
            aria-label="切換明暗主題"
            disabled={displayPreference.isPending || saveDisplayPreference.isPending}
          >
            {theme === "dark" ? "☼" : "☾"}
          </Button>
        </div>
      </header>
      <aside
        className="shell-sidebar shell-sidebar-desktop"
        aria-label="側邊導覽"
        aria-hidden={drawerOpen || undefined}
        inert={drawerOpen || undefined}
      >
        <Navigation favorites={favorites} toggleFavorite={toggleFavorite} onNavigate={closeDrawer} />
      </aside>
      {drawerOpen && (
        <>
          <button className="drawer-backdrop" type="button" tabIndex={-1} aria-label="關閉導覽" onClick={closeDrawer} />
          <aside
            id="mobile-navigation-drawer"
            ref={drawerRef}
            className="shell-sidebar mobile-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="行動版導覽"
            onKeyDown={trapDrawerFocus}
          >
            <div className="drawer-heading">
              <strong>導覽</strong>
              <button
                ref={drawerCloseRef}
                type="button"
                className="ui-button ui-button-ghost drawer-close"
                aria-label="關閉導覽"
                onClick={closeDrawer}
              >
                ×
              </button>
            </div>
            <Navigation favorites={favorites} toggleFavorite={toggleFavorite} onNavigate={closeDrawer} />
          </aside>
        </>
      )}
      <main className="shell-main" inert={drawerOpen || undefined}>
        <Outlet />
      </main>
      <nav className="mobile-dock" aria-label="行動版快速導覽" inert={drawerOpen || undefined}>
        {NAV_ITEMS.filter((item) => ["dashboard", "activities", "recovery"].includes(item.id)).map((item) => (
          <NavLink key={item.id} to={item.path} end={item.path === "/"} onClick={closeDrawer}>
            <span aria-hidden="true">{item.icon}</span>
            <span>{item.label}</span>
          </NavLink>
        ))}
        <Button variant="ghost" onClick={(event) => openDrawer(event.currentTarget)} aria-label="更多導覽">•••</Button>
      </nav>
    </div>
  );
}
