import { useEffect, useRef, useState, type FormEvent } from "react";
import Markdown from "react-markdown";
import { useSearchParams } from "react-router-dom";
import { api } from "../services/apiClient";

type Message = { role: "user" | "assistant"; content: string };

// A request that never answers must end in a visible message, not a frozen chat.
const within = <T,>(request: Promise<T>) => Promise.race([request, new Promise<never>((_, reject) =>
  setTimeout(() => reject(new Error("The server did not answer in time. It may be waking up, so try again in a minute.")), 75000))]);

export function Iris() {
  const [open, setOpen] = useState(false);
  const project = useSearchParams()[0].get("project");
  return (
    <div className="iris">
      {open && <Chat key={project ?? "general"} project={project} close={() => setOpen(false)} />}
      {!open && <button onClick={() => setOpen(true)}>Ask IRIS</button>}
    </div>
  );
}

function Chat({ project, close }: { project: string | null; close: () => void }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [large, setLarge] = useState(false);
  const [error, setError] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const sent = useRef(false);
  const query = project ? `?project_id=${project}` : "";

  useEffect(() => {
    within(api<Message[]>(`/api/iris/history${query}`))
      // A slow history response must not replace a newer reply.
      .then((history) => { if (!sent.current) setMessages(history); }, (e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, [query]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages, busy]);

  async function send(event?: FormEvent) {
    event?.preventDefault();
    const text = question.trim();
    if (!text || busy) return;
    sent.current = true;
    setBusy(true);
    setError("");
    try {
      setMessages(await within(api<Message[]>("/api/iris/chat", { question: text, project_id: project ? Number(project) : null })));
      setQuestion("");
    } catch (e) {
      setError((e as Error).message); // the question stays in the box
    }
    setBusy(false);
  }

  async function clear() {
    try {
      await api(`/api/iris/history${query}`, undefined, "DELETE");
      setMessages([]);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section className={large ? "chat large" : "chat"} aria-label="IRIS" onKeyDown={(e) => e.key === "Escape" && close()}>
      <div className="chat-head">
        <div><b>IRIS</b><br /><small>{project ? "Open project, latest saved version" : "General help"}</small></div>
        <button className="ghost" onClick={() => setLarge(!large)}>{large ? "Shrink" : "Expand"}</button>
        <button className="ghost" onClick={close}>Close</button>
      </div>
      <div className="messages">
        {loading && <p className="loading">Loading your conversation…</p>}
        {!loading && !messages.length && !error && <p className="muted">Ask about requirements, risks or what to ask your client.</p>}
        {messages.map((m, i) => <div key={i} className={m.role}><Markdown>{m.content}</Markdown></div>)}
        {busy && <p role="status" className="loading">IRIS is thinking…</p>}
        {error && <p role="alert">{error}</p>}
        <div ref={end} />
      </div>
      <form onSubmit={(e) => void send(e)}>
        <textarea autoFocus aria-label="Ask IRIS" placeholder="Ask IRIS (Enter to send)" rows={2} maxLength={2000} value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); }
          }} />
        <button disabled={busy || !question.trim()}>Send</button>
      </form>
      {!!messages.length && (
        <div className="chat-foot">
          <button className="ghost" onClick={() => void navigator.clipboard.writeText(messages.at(-1)!.content)}>Copy last reply</button>
          <button className="ghost" disabled={busy} onClick={() => void clear()}>Clear conversation</button>
        </div>
      )}
    </section>
  );
}
