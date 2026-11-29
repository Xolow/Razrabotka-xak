import { readFileSync } from "node:fs";
import path from "node:path";

import { Console } from "./console";

export default function Page() {
  const html = readFileSync(path.join(process.cwd(), "shell.html"), "utf8");
  return <Console html={html} />;
}
