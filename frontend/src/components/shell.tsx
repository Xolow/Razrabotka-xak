"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { logout } from "@/api/auth";
export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname(),
    router = useRouter();
  useEffect(() => {
    if (path != "/login" && !sessionStorage.getItem("token"))
      router.replace("/login");
  }, [path, router]);
  if (path === "/login") return <main>{children}</main>;
  return (
    <>
      <nav>
        <Link href="/dashboard">Главная</Link>{" "}
        <Link href="/students">Студенты</Link>{" "}
        <Link href="/events">Мероприятия</Link>{" "}
        <Link href="/registrations">Регистрации</Link>{" "}
        <Link href="/import">Импорт</Link>{" "}
        <Link href="/analytics">Аналитика</Link>{" "}
        <button
          onClick={async () => {
            try {
              await logout();
            } finally {
              sessionStorage.removeItem("token");
              router.push("/login");
            }
          }}
        >
          Выйти
        </button>
      </nav>
      <main>{children}</main>
    </>
  );
}
