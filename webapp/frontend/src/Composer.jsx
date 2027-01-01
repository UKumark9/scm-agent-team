import { useLayoutEffect, useRef, useState } from "react";

export default function Composer({ blocked, placeholder, onSend }) {
  const [text, setText] = useState("");
  const input = useRef(null);

  useLayoutEffect(() => {
    // Grow with the text.
    input.current.style.height = "auto";
    input.current.style.height = `${input.current.scrollHeight + 2}px`;
  }, [text]);

  async function submit(event) {
    event.preventDefault();
    const question = text.trim();
    if (!question || blocked) return;
    if (await onSend(question)) setText(""); // only once the server has it
  }

  function onKeyDown(event) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) submit(event);
  }

  return (
    <form id="form" onSubmit={submit}>
      <textarea id="input" ref={input} rows={1} maxLength={4000} autoFocus value={text}
        placeholder={placeholder} aria-label="Your question"
        onChange={(event) => setText(event.target.value)} onKeyDown={onKeyDown} />
      <button id="send" className="primary" disabled={blocked}>Send</button>
    </form>
  );
}
