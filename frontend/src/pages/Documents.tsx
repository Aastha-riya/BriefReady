import { useState } from "react";
import { api } from "../services/apiClient";
import { ProjectPage, type Ctx } from "./common";

function download(blob: Blob, name: string) {
  const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function Brief({ analysis, busy, run }: Ctx) {
  const [brief, setBrief] = useState("");
  return (
    <>
      <div className="row">
        <button disabled={busy} onClick={() => void run(async () =>
          setBrief((await api<{ markdown: string }>("/api/brief", { analysis })).markdown))}>Generate brief</button>
        {brief && (
          <>
            <button onClick={() => void navigator.clipboard.writeText(brief)}>Copy</button>
            <button onClick={() => download(new Blob([brief], { type: "text/markdown" }), "brief.md")}>Download Markdown</button>
            <button disabled={busy} onClick={() => void run(async () =>
              download(await api<Blob>("/api/export/brief-pdf", { markdown: brief }), "brief.pdf"))}>Download PDF</button>
          </>
        )}
      </div>
      {brief && <pre className="doc">{brief}</pre>}
    </>
  );
}

export const Specification = () => (
  <ProjectPage title="Specification">{(ctx) => <Brief key={ctx.version.id} {...ctx} />}</ProjectPage>
);
