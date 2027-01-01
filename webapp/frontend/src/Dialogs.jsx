import { useEffect, useId, useRef, useState } from "react";
import { api } from "./api.js";
import { Problem } from "./Messages.jsx";

function Dialog({ title, error, loading, onClose, children }) {
  const dialog = useRef(null);
  const titleId = useId();
  useEffect(() => {
    const node = dialog.current;
    node.showModal();
    return () => node.close();
  }, []);
  return (
    <dialog ref={dialog} aria-labelledby={titleId} onCancel={onClose}>
      <h2 id={titleId}>{title}</h2>
      <div className="dialog-body">
        {error && <Problem text={error} />}
        {loading && !error ? "Loading" : children}
      </div>
      <button onClick={onClose}>Close</button>
    </dialog>
  );
}

/** What the server says at this path, or null until it answers. */
function useLoaded(path) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let closed = false;
    api(path).then(
      (reply) => { if (!closed) setData(reply); },
      (failure) => { if (!closed) setError(failure.message); },
    );
    return () => { closed = true; };
  }, [path]);
  return { data, setData, error, setError };
}

export function MemoryDialog({ onClose }) {
  const { data, setData, error, setError } = useLoaded("memory");
  async function forget(id) {
    try {
      await api(`memory/${id}`, "DELETE");
      setData((before) => ({ facts: before.facts.filter((fact) => fact.id !== id) }));
    } catch (failure) {
      setError(failure.message);
    }
  }
  return (
    <Dialog title="What it knows about you" error={error} loading={!data} onClose={onClose}>
      {data?.facts.map(({ id, text }) => (
        <div key={id} className="row"><span>{text}</span><button onClick={() => forget(id)}>Forget</button></div>
      ))}
      {data?.facts.length === 0 &&
        "Nothing yet. Tell the team something lasting, such as which state you manage."}
    </Dialog>
  );
}

export function EscalationsDialog({ onClose }) {
  const { data, error } = useLoaded("escalations");
  return (
    <Dialog title="Approved escalations" error={error} loading={!data} onClose={onClose}>
      <p>Shared by everyone with an account here. They are saved in a file, and nothing has been sent.</p>
      {data?.tickets.map((ticket) => (
        <div key={ticket.order_id} className="row">
          <span>{ticket.order_id}: {ticket.severity}, {ticket.days_late} days late, for the {ticket.send_to}</span>
        </div>
      ))}
      {data?.tickets.length === 0 && "None yet."}
    </Dialog>
  );
}

export function ContextDialog({ chatId, onClose }) {
  const { data, error } = useLoaded(`chats/${chatId}/context`);
  return (
    <Dialog title="What the supervisor sees" error={error} loading={!data} onClose={onClose}>
      <pre>{data?.text}</pre>
    </Dialog>
  );
}
