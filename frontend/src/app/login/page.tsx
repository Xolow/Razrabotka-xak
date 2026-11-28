"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { login } from "@/api/auth";
import { ApiError } from "@/api/client";
import { message } from "@/components/common";
import { TextField } from "@/components/text-field";
import { ArrowRight } from "@/lib/icons";

export default function Login() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const router = useRouter();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const submittedUsername = String(fields.get("username") ?? "").trim();
    const submittedPassword = String(fields.get("password") ?? "");
    if (busy) return;
    if (!submittedUsername || !submittedPassword.trim()) {
      setError("Введите логин и пароль.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const response = await login(submittedUsername, submittedPassword);
      sessionStorage.setItem("token", response.access_token);
      router.push("/dashboard");
    } catch (error) {
      setError(
        error instanceof ApiError && error.code === "UNAUTHORIZED"
          ? "Неверный логин или пароль."
          : message(error),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-dvh flex-col items-center px-4 pt-[max(3rem,env(safe-area-inset-top))] pb-10 md:pt-16">
      <h1 className="sr-only">Вход</h1>
      <form
        className="login-form flex w-full max-w-[440px] flex-col gap-3 rounded-[24px] bg-[#1a1c22] p-4 md:rounded-[28px] md:p-5"
        onSubmit={submit}
      >
        <TextField
          label="Логин"
          value={username}
          onChange={setUsername}
          autoComplete="username"
          name="username"
          required
        />
        <TextField
          label="Пароль"
          value={password}
          onChange={setPassword}
          type="password"
          autoComplete="current-password"
          name="password"
          required
        />
        {error && (
          <p className="text-[13px] text-red-400" role="alert">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="mt-1 inline-flex h-[54px] items-center justify-center gap-2 rounded-[12px] bg-[#0066ff] text-[17px] font-semibold text-white transition-colors hover:bg-[#0052cc] disabled:opacity-50 md:h-[56px]"
        >
          {busy ? "Вход…" : "Войти"}
          <ArrowRight size={18} />
        </button>
      </form>
    </main>
  );
}
