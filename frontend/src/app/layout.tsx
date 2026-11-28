import "./style.css";
import type { ReactNode } from "react";
import { Shell } from "@/components/shell";
export const metadata = { title: "Студенческий клуб" };
export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="ru">
      <body>
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
