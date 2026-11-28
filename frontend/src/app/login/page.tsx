"use client";
import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { login } from "@/api/auth";
import { ErrorText, message } from "@/components/common";
export default function Login() {
  const [username, U] = useState(""),
    [password, P] = useState(""),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  const router = useRouter();
  async function submit(e: FormEvent) {
    e.preventDefault();
    B(true);
    E("");
    try {
      const r = await login(username, password);
      sessionStorage.setItem("token", r.access_token);
      router.push("/dashboard");
    } catch (e) {
      E(message(e));
    } finally {
      B(false);
    }
  }
  return (
    <>
      <h1>Вход</h1>
      <form onSubmit={submit}>
        <label>
          Имя пользователя{" "}
          <input
            required
            autoComplete="username"
            value={username}
            onChange={(e) => U(e.target.value)}
          />
        </label>
        <label>
          Пароль{" "}
          <input
            required
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => P(e.target.value)}
          />
        </label>
        <ErrorText value={error} />
        <button disabled={busy}>Войти</button>
      </form>
    </>
  );
}
