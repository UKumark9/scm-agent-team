import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "./api.js";
import Composer from "./Composer.jsx";
import { ContextDialog, EscalationsDialog, MemoryDialog } from "./Dialogs.jsx";
import Messages, { Problem } from "./Messages.jsx";
import Sidebar from "./Sidebar.jsx";

const STARTERS = [
  "Which state has the worst late rate, and how much revenue does it bring in?",
  "Do a health check on SP",
  "Which late orders in RJ should we deal with first?",
  "What is a customer owed for a Critical delay?",
];

const idInAddress = () => window.location.hash.slice(1) || null;

export default function ChatPage({ user, onSignOut }) {
  // The address holds the chat's ID, so refresh and the Back button work.
  const [chatId, setChatId] = useState(idInAddress);
  const [loaded, setLoaded] = useState(null); // the last chat the server described
  const [chats, setChats] = useState([]);
  const [steps, setSteps] = useState([]);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [dialog, setDialog] = useState(null);
  const scroll = useRef(null);

  const chat = loaded?.id === chatId ? loaded : null;
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  const go = useCallback((id) => {
    if (idInAddress() !== id)
      window.history.pushState(null, "", id ? `#${id}` : window.location.pathname);
    setChatId(id);
    setError("");
    setMenuOpen(false);
  }, []);

  useEffect(() => {
    const moved = () => { setChatId(idInAddress()); setError(""); };
    window.addEventListener("popstate", moved);
    return () => window.removeEventListener("popstate", moved);
  }, []);

  // Load the open chat and the list, and ignore replies for a chat you have left.
  useEffect(() => {
    let left = false;
    async function load() {
      try {
        if (chatId) {
          const reply = await api(`chats/${chatId}`);
          if (left) return;
          setLoaded(reply);
          setSteps(reply.steps);
        }
        const list = await api("chats");
        if (!left) setChats(list.chats);
      } catch (failure) {
        if (left) return;
        setError(failure.status === 404 ? "That chat no longer exists." : failure.message);
        if (failure.status === 404) {
          window.history.replaceState(null, "", window.location.pathname);
          setChatId(null);
        }
      }
    }
    load();
    return () => { left = true; };
  }, [chatId, version]);

  // Follow the team's progress while it works.
  useEffect(() => {
    if (!chat?.running) return;
    const live = new EventSource(`/api/chats/${chat.id}/events`);
    // The server starts from the first step again after a dropped connection.
    live.onopen = () => setSteps([]);
    live.addEventListener("step", (event) => {
      const step = JSON.parse(event.data);
      setSteps((before) => [...before, step]);
    });
    live.addEventListener("done", () => { live.close(); reload(); });
    live.onerror = () => { if (live.readyState === EventSource.CLOSED) reload(); };
    return () => live.close();
  }, [chat, reload]);

  useEffect(() => {
    document.title = `${chat?.title ?? "New chat"} - Supply chain team`;
  }, [chat?.title]);

  useLayoutEffect(() => {
    scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [chat, error]);
  useLayoutEffect(() => {
    // Keep up with new steps, unless you have scrolled up to read something.
    const box = scroll.current;
    if (box.scrollHeight - box.scrollTop - box.clientHeight < 120) box.scrollTop = box.scrollHeight;
  }, [steps]);

  /** Runs an action and shows what went wrong, if anything. True if it worked. */
  async function attempt(action) {
    setBusy(true);
    setError("");
    try {
      await action();
      return true;
    } catch (failure) {
      setError(failure.message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  const send = (text) =>
    attempt(async () => {
      const { id } = await api(chatId ? `chats/${chatId}/messages` : "chats", "POST", { text });
      if (id === chatId) reload();
      else go(id);
    });

  const decide = (approved, comment) =>
    attempt(async () => {
      const order_id = chat.ticket.order_id;
      await api(`chats/${chat.id}/decision`, "POST", { order_id, approved, comment });
      reload();
    });

  const resume = () =>
    attempt(async () => {
      await api(`chats/${chat.id}/resume`, "POST", {});
      reload();
    });

  const remove = ({ id, title }) => {
    if (!window.confirm(`Delete "${title}"? This can't be undone.`)) return;
    attempt(async () => {
      await api(`chats/${id}`, "DELETE");
      if (id === chatId) go(null);
      else reload();
    });
  };

  const blocked = busy || !!(chatId && !chat) || !!chat?.running || !!chat?.ticket;
  const close = () => setDialog(null);

  return (
    <div className={menuOpen ? "app menu-open" : "app"}>
      <Sidebar user={user} chats={chats} openId={chatId} onOpen={go} onDelete={remove}
        onDialog={setDialog} onSignOut={() => attempt(onSignOut)} />
      <div id="shade" onClick={() => setMenuOpen(false)} />

      <main>
        <header>
          <button id="menu" aria-label="Show chats" onClick={() => setMenuOpen(true)}>☰</button>
          <h1>{chat?.title ?? (chatId ? "Loading" : "New chat")}</h1>
          {chat && <button onClick={() => setDialog("context")}>Context</button>}
        </header>

        <div id="scroll" ref={scroll}>
          {!chatId && (
            <section id="welcome">
              <h2>What do you want to know?</h2>
              <p>Deliveries, sales, forecasts and policies for a Brazilian online store,
                September 2016 to October 2018.</p>
              <div id="starters">
                {STARTERS.map((text) => (
                  <button key={text} disabled={blocked} onClick={() => send(text)}>{text}</button>
                ))}
              </div>
            </section>
          )}
          <section id="messages" aria-live="polite">
            {chat && <Messages chat={chat} steps={steps} busy={busy} onDecide={decide} onResume={resume} />}
            {error && <Problem text={error} />}
          </section>
        </div>

        <Composer key={chatId ?? "new"} blocked={blocked} onSend={send}
          placeholder={chat?.ticket ? "Approve or reject the escalation first" : "Ask the team"} />
        <p id="hint">Answers can be wrong. Check important figures.</p>
      </main>

      {dialog === "memory" && <MemoryDialog onClose={close} />}
      {dialog === "escalations" && <EscalationsDialog onClose={close} />}
      {dialog === "context" && chat && <ContextDialog chatId={chat.id} onClose={close} />}
    </div>
  );
}
