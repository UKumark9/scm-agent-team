import { useState } from "react";
import Markdown from "./Markdown.jsx";

export default function Messages({ chat, steps, busy, onDecide, onResume }) {
  const { messages, running, ticket, unfinished, error } = chat;
  const items = messages.map((message, i) => (
    <div key={i} className={`message ${message.role}`}>
      {message.role === "user" ? message.text : <Markdown text={message.text} />}
    </div>
  ));
  if (running || steps.length) {
    // Progress belongs between the last question and its answer.
    const answered = messages.at(-1)?.role === "assistant" && !running;
    const work = <Work key={`work-${running}`} steps={steps} running={running} />;
    items.splice(answered ? items.length - 1 : items.length, 0, work);
  }
  return (
    <>
      {items}
      {ticket && <Ticket key={ticket.order_id} ticket={ticket} busy={busy} onDecide={onDecide} />}
      {unfinished && (
        <Problem text={error ?? "This question wasn't finished."} busy={busy} onRetry={onResume} />
      )}
      {error && !unfinished && <Problem text={error} />}
    </>
  );
}

function Work({ steps, running }) {
  const [open, setOpen] = useState(running);
  return (
    <details className={running ? "work live" : "work"} open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{running ? "The team is working" : "How the team worked"}</summary>
      <ol>{steps.map((text, i) => <Step key={i} text={text} />)}</ol>
    </details>
  );
}

function Step({ text }) {
  const named = text.match(/^\[(.+?)\]\s*(.*)$/);
  return named ? <li><b>{named[1]}</b> {named[2]}</li> : <li>{text.trim().replace(/^->/, "→")}</li>;
}

function Ticket({ ticket, busy, onDecide }) {
  const [comment, setComment] = useState("");
  return (
    <div className="notice ticket">
      <h3>Save this escalation?</h3>
      <dl>
        {Object.entries(ticket).map(([name, value]) => (
          <div key={name}><dt>{name.replaceAll("_", " ")}</dt><dd>{String(value)}</dd></div>
        ))}
      </dl>
      <input value={comment} onChange={(event) => setComment(event.target.value)} maxLength={500}
        placeholder="Reason, if you reject it (optional)" aria-label="Reason for rejecting" />
      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => onDecide(true, comment)}>Approve</button>
        <button disabled={busy} onClick={() => onDecide(false, comment)}>Reject</button>
      </div>
    </div>
  );
}

export function Problem({ text, busy, onRetry }) {
  return (
    <div className="notice error" role="alert">
      <p>{text}</p>
      {onRetry && <button disabled={busy} onClick={onRetry}>Try again</button>}
    </div>
  );
}
