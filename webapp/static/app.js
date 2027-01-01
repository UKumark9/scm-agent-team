import { el, markdown } from "./markdown.js";

const $ = (id) => document.getElementById(id);
const STARTERS = [
  "Which state has the worst late rate, and how much revenue does it bring in?",
  "Do a health check on SP",
  "Which late orders in RJ should we deal with first?",
  "What is a customer owed for a Critical delay?",
];

let chat = null; // the open chat, as the server describes it
let live = null; // the connection that reports progress
let opening = 0; // ignores slow replies for a chat you have already left

async function api(path, method = "GET", body) {
  let response;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      headers: { "Content-Type": "application/json", "X-Requested-With": "scm-chat" },
      body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error("Can't reach the server. Is webapp/server.py still running?");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

// ── Showing things ──────────────────────────────────────────────────────────

function step(text) {
  const named = text.match(/^\[(.+?)\]\s*(.*)$/);
  return named ? el("li", {}, el("b", {}, named[1]), ` ${named[2]}`) : el("li", {}, text.trim().replace(/^->/, "→"));
}

function work(steps, running) {
  const details = el("details", { className: running ? "work live" : "work", open: running });
  details.append(
    el("summary", {}, running ? "The team is working" : "How the team worked"),
    el("ol", {}, ...steps.map(step)),
  );
  return details;
}

function ticketCard(ticket) {
  const details = el("dl");
  for (const [name, value] of Object.entries(ticket))
    details.append(el("dt", {}, name.replaceAll("_", " ")), el("dd", {}, String(value)));
  const comment = el("input", { placeholder: "Reason, if you reject it (optional)", maxLength: 500 });
  comment.setAttribute("aria-label", "Reason for rejecting");
  const decide = (approved) =>
    act(() => api(`chats/${chat.id}/decision`, "POST", {
      order_id: ticket.order_id, approved, comment: comment.value,
    }));
  return el("div", { className: "notice ticket" },
    el("h3", {}, "Save this escalation?"), details, comment,
    el("div", { className: "actions" },
      el("button", { className: "primary", onclick: () => decide(true) }, "Approve"),
      el("button", { onclick: () => decide(false) }, "Reject")));
}

function errorCard(text, retry) {
  const card = el("div", { className: "notice error" }, el("p", {}, text));
  if (retry)
    card.append(el("button", { onclick: () => act(() => api(`chats/${chat.id}/resume`, "POST", {})) }, "Try again"));
  return card;
}

function render() {
  const messages = chat?.messages ?? [];
  $("welcome").hidden = !!chat;
  $("show-context").hidden = !chat;
  $("title").textContent = chat?.title ?? "New chat";
  document.title = chat ? `${chat.title} - Supply chain team` : "Supply chain team";

  const nodes = messages.map((m) => {
    const node = el("div", { className: `message ${m.role}` });
    node.append(m.role === "user" ? m.text : markdown(m.text));
    return node;
  });
  if (chat) {
    // Progress belongs between the last question and its answer.
    const answered = messages.at(-1)?.role === "assistant" && !chat.running;
    const details = chat.running || chat.steps.length ? [work(chat.steps, chat.running)] : [];
    nodes.splice(answered ? nodes.length - 1 : nodes.length, 0, ...details);
    if (chat.ticket) nodes.push(ticketCard(chat.ticket));
    if (chat.unfinished) nodes.push(errorCard(chat.error ?? "This question wasn't finished.", true));
    else if (chat.error) nodes.push(errorCard(chat.error));
  }
  $("messages").replaceChildren(...nodes);
  const blocked = !!(chat?.running || chat?.ticket);
  $("send").disabled = blocked;
  $("input").placeholder = chat?.ticket ? "Approve or reject the escalation first" : "Ask the team";
  toEnd();
}

const toEnd = () => { $("scroll").scrollTop = $("scroll").scrollHeight; };

async function listChats() {
  const { chats } = await api("chats");
  $("chats").replaceChildren(...chats.map(({ id, title }) => {
    const name = el("button", { className: "name", title, onclick: () => go(id) }, title);
    const remove = el("button", { className: "remove", title: "Delete chat" }, "×");
    remove.setAttribute("aria-label", `Delete chat: ${title}`);
    remove.onclick = () => {
      if (confirm(`Delete "${title}"? This can't be undone.`))
        attempt(async () => {
          await api(`chats/${id}`, "DELETE");
          if (chat?.id === id) go(null);
          await listChats();
        });
    };
    if (id === chat?.id) name.setAttribute("aria-current", "page");
    return el("div", { className: id === chat?.id ? "chat open" : "chat" }, name, remove);
  }));
}

// ── Doing things ────────────────────────────────────────────────────────────

async function attempt(action) {
  try { await action(); return true; } catch (error) {
    $("messages").append(errorCard(error.message));
    toEnd();
    return false;
  }
}

// Do something to the open chat, then show the result and follow the progress.
async function act(action) {
  document.querySelectorAll("#messages button").forEach((button) => { button.disabled = true; });
  const id = chat.id;
  const worked = await attempt(action);
  if (worked && chat?.id === id) await open(id);
  else document.querySelectorAll("#messages button").forEach((button) => { button.disabled = false; });
}

function follow(id) {
  live = new EventSource(`/api/chats/${id}/events`);
  const list = () => document.querySelector(".work.live ol");
  // The server starts from the first step again after a dropped connection.
  live.onopen = () => list()?.replaceChildren();
  live.addEventListener("step", (event) => {
    const atEnd = $("scroll").scrollHeight - $("scroll").scrollTop - $("scroll").clientHeight < 80;
    list()?.append(step(JSON.parse(event.data)));
    if (atEnd) toEnd();
  });
  live.addEventListener("done", () => attempt(() => open(id)));
}

async function open(id) {
  live?.close();
  live = null;
  const mine = ++opening;
  const loaded = id ? await api(`chats/${id}`) : null;
  if (mine !== opening) return;
  chat = loaded;
  render();
  if (chat?.running) follow(id);
  await listChats();
}

// The address holds the chat's ID, so refresh and the Back button work.
function go(id) {
  document.body.classList.remove("menu-open");
  const hash = id ? `#${id}` : "";
  if (location.hash === hash) return show();
  history.pushState(null, "", hash || location.pathname);
  return show();
}

async function show() {
  const id = location.hash.slice(1) || null;
  if (!(await attempt(() => open(id))) && id) {
    // Most likely a chat that was deleted.
    chat = null;
    history.replaceState(null, "", location.pathname);
  }
  $("input").focus();
}

async function send(text) {
  text = text.trim();
  if (!text || $("send").disabled) return;
  $("send").disabled = true;
  const path = chat ? `chats/${chat.id}/messages` : "chats";
  const worked = await attempt(async () => {
    const { id } = await api(path, "POST", { text });
    $("input").value = ""; // only once the server has it
    grow();
    if (chat?.id === id) await open(id);
    else await go(id);
  });
  if (!worked) $("send").disabled = false;
}

function grow() {
  $("input").style.height = "auto";
  $("input").style.height = `${$("input").scrollHeight + 2}px`;
}

function showDialog(title, ...content) {
  $("dialog-title").textContent = title;
  $("dialog-body").replaceChildren(...content);
  if (!$("dialog").open) $("dialog").showModal();
}

async function showMemory() {
  const { facts } = await api("memory");
  const rows = facts.map(({ id, text }) =>
    el("div", { className: "row" }, el("span", {}, text),
      el("button", { onclick: () => attempt(async () => { await api(`memory/${id}`, "DELETE"); await showMemory(); }) }, "Forget")));
  showDialog("What it knows about you",
    ...(rows.length ? rows : ["Nothing yet. Tell the team something lasting, such as which state you manage."]));
}

async function showEscalations() {
  const { tickets } = await api("escalations");
  const rows = tickets.map((t) =>
    el("div", { className: "row" }, el("span", {}, `${t.order_id}: ${t.severity}, ${t.days_late} days late, for the ${t.send_to}`)));
  showDialog("Approved escalations", el("p", {}, "These are saved in a file. Nothing has been sent."),
    ...(rows.length ? rows : ["None yet."]));
}

// ── Start ───────────────────────────────────────────────────────────────────

$("starters").append(...STARTERS.map((text) => el("button", { onclick: () => send(text) }, text)));
$("form").onsubmit = (event) => { event.preventDefault(); send($("input").value); };
$("input").oninput = grow;
$("input").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    send($("input").value);
  }
};
$("new-chat").onclick = () => go(null);
$("menu").onclick = () => document.body.classList.add("menu-open");
$("shade").onclick = () => document.body.classList.remove("menu-open");
$("show-memory").onclick = () => attempt(showMemory);
$("show-escalations").onclick = () => attempt(showEscalations);
$("show-context").onclick = () => attempt(async () =>
  showDialog("What the supervisor sees", el("pre", {}, (await api(`chats/${chat.id}/context`)).text)));
window.onpopstate = show;
show();
