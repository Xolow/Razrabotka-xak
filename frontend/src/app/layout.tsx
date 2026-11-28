import "./style.css";
import type { Viewport } from "next";
import type { ReactNode } from "react";
import { Shell } from "@/components/shell";

export const viewport: Viewport = { themeColor: "#0c0d10", viewportFit: "cover" };

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="ru">
      <body className="antialiased">
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
