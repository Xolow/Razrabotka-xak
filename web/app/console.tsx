"use client";

import { useEffect, useRef } from "react";

type ClientModule = {
  start: () => void;
  stop: () => void;
};

export function Console({ html }: { html: string }) {
  const host = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const node = host.current;
    if (!node) return;
    node.innerHTML = html;
    let cancelled = false;
    let client: ClientModule | undefined;
    void import("../legacy/app.js").then((mod) => {
      client = mod as ClientModule;
      if (!cancelled) client.start();
    });
    return () => {
      cancelled = true;
      client?.stop();
    };
  }, [html]);

  return <div ref={host} />;
}
