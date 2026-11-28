"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { logout } from "@/api/auth";
import { CheckCircle, Clock, FolderInput, Home, LayoutGrid, LogOut, MoreHorizontal, Users } from "@/lib/icons";
import { cn } from "@/lib/utils";

const navItems = [
  { href: "/dashboard", label: "Главная", icon: Home },
  { href: "/students", label: "Студенты", icon: Users },
  { href: "/events", label: "Мероприятия", icon: Clock },
  { href: "/registrations", label: "Регистрации", icon: CheckCircle },
  { href: "/import", label: "Импорт", icon: FolderInput },
  { href: "/analytics", label: "Аналитика", icon: LayoutGrid },
];

const mobileTab = "relative flex flex-col items-center justify-end gap-1 pb-0.5 transition-colors duration-75 select-none";

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const moreButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (path !== "/login" && !sessionStorage.getItem("token")) {
      router.replace("/login");
    }
  }, [path, router]);

  if (path === "/login") return children;

  function isCurrent(href: string) {
    return path === href || path.startsWith(href + "/");
  }

  function closeMore() {
    setOpen(false);
    moreButton.current?.focus();
  }

  async function signOut() {
    try {
      await logout();
    } finally {
      setOpen(false);
      sessionStorage.removeItem("token");
      router.push("/login");
    }
  }

  function sideLink({ href, label, icon: Icon }: (typeof navItems)[number], close?: () => void) {
    const active = isCurrent(href);
    return (
      <Link
        key={href}
        href={href}
        aria-current={active ? "page" : undefined}
        onNavigate={close}
        className={cn(
          "flex w-full items-center gap-3 rounded-[14px] px-3 py-2.5 text-[14px] transition-colors duration-100",
          active ? "bg-[#1a1c22] text-white" : "text-white/55 hover:bg-white/[0.04] hover:text-white/85",
        )}
      >
        <Icon size={18} className={active ? "text-white" : "text-white/45"} />
        {label}
      </Link>
    );
  }

  return (
    <div className="cabinet-shell flex overflow-hidden bg-[#0c0d10] text-white">
      <a className="skip-link" href="#main-content">К содержимому</a>
      <aside className="hidden min-h-0 w-[240px] shrink-0 flex-col px-3 py-5 pt-10 md:flex">
        <nav aria-label="Разделы" className="min-h-0 flex-1 space-y-0.5 overflow-y-auto">
          {navItems.map((item) => sideLink(item))}
        </nav>
        <div className="shrink-0 px-2 pt-4 text-[12px] text-white/45">
          <button type="button" className="flex items-center gap-1.5 transition-colors hover:text-white/50" onClick={signOut}>
            <LogOut size={12} />
            Выйти
          </button>
        </div>
      </aside>

      <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        <header className="sticky top-0 z-40 flex shrink-0 justify-end bg-[#0c0d10]/95 px-4 pt-[env(safe-area-inset-top)] backdrop-blur md:hidden">
          <button type="button" onClick={signOut} className="h-11 w-12 text-right text-[12px] text-white/45 hover:text-white/70">
            Выйти
          </button>
        </header>

        <main id="main-content" tabIndex={-1} className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-6 pb-24 md:px-10 md:py-10 lg:px-14">
          <div className={cn(
            "workspace pb-8 md:pb-16",
            isCurrent("/analytics") ? "w-full" : "max-w-[720px]",
          )}>
            {children}
          </div>
        </main>
      </div>

      <nav
        className="mobile-tab-bar fixed inset-x-0 bottom-0 z-40 border-t border-white/[0.06] bg-[#12141a] md:hidden"
        aria-label="Разделы"
        onKeyDown={(event) => {
          if (event.key === "Escape" && open) closeMore();
        }}
      >
        <div className="grid h-[52px] grid-cols-4">
          {navItems.slice(0, 3).map(({ href, label, icon: Icon }) => (
            <Link
              key={href}
              href={href}
              aria-current={isCurrent(href) ? "page" : undefined}
              onNavigate={() => setOpen(false)}
              className={cn(mobileTab, isCurrent(href) ? "text-[#0066ff]" : "text-white/40")}
            >
              <Icon size={22} />
              <span className="text-[11px] leading-none font-semibold">{label}</span>
            </Link>
          ))}
          <button
            ref={moreButton}
            type="button"
            aria-expanded={open}
            aria-controls={open ? "extra-sections" : undefined}
            onClick={() => setOpen(!open)}
            className={cn(mobileTab, open || navItems.slice(3).some(({ href }) => isCurrent(href)) ? "text-[#0066ff]" : "text-white/40")}
          >
            <MoreHorizontal size={22} />
            <span className="text-[11px] leading-none font-semibold">Ещё</span>
          </button>
        </div>
        {open && (
          <div id="extra-sections" className="absolute inset-x-0 bottom-full rounded-t-[18px] border-b border-white/[0.06] bg-[#12141a] px-3 py-2">
            {navItems.slice(3).map((item) => sideLink(item, closeMore))}
          </div>
        )}
      </nav>
    </div>
  );
}
