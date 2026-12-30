import { useEffect, useState, type FormEvent } from "react";
import Markdown from "react-markdown";
import { useSearchParams } from "react-router-dom";
import { api } from "../services/apiClient";

type Message = { role: "user" | "assistant"; content: string };

export function Iris() {
  const [open, setOpen] = useState(false);
  const project = useSearchParams()[0].get("project");
  return (
    <div className="iris">
      {/* key: each project has its own conversation and state */}
      {open && <Chat key={project ?? "general"} project={project} />}
      <button aria-expanded={open} onClick={() => setOpen(!open)}>💬 Ask IRIS</button>
    </div>
  );
}

function Chat({ project }: { project: string | null }) {
  const [messages, setMessages] = useState<Message[] | null>(null);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const query = project ? `?project_id=${project}` : "";

  useEffect(() => {
    api<Message[]>(`/api/iris/history${query}`).then(setMessages, (e: Error) => setError(e.message));
  }, [query]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }

  function send(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      setMessages(await api<Message[]>("/api/iris/chat", { question, project_id: project ? Number(project) : null }));
      setQuestion(""); // kept on failure so it can be sent again
    });
  }

  return (
    <section className="chat" aria-label="IRIS">
      <small>{project ? "About the open project's latest saved version." : "General help. Open a project for project answers."}</small>
      <div className="messages">
        {messages?.map((m, i) => <div key={i} className={m.role}><Markdown>{m.content}</Markdown></div>)}
      </div>
      <p role="status">{busy ? "IRIS is thinking…" : ""}</p>
      <p role="alert">{error}</p>
      <form className="row" onSubmit={send}>
        <input aria-label="Ask IRIS" placeholder="Ask IRIS" maxLength={2000} required value={question}
          disabled={busy || !messages} onChange={(e) => setQuestion(e.target.value)} />
        <button disabled={busy || !messages}>Send</button>
      </form>
      {!!messages?.length && (
        <div className="row">
          <button disabled={busy} onClick={() => void navigator.clipboard.writeText(messages.at(-1)!.content)}>Copy last reply</button>
          <button disabled={busy} onClick={() => void run(async () => {
            await api(`/api/iris/history${query}`, undefined, "DELETE");
            setMessages([]);
          })}>Clear conversation</button>
        </div>
      )}
    </section>
  );
}
