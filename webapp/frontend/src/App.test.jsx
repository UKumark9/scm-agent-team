import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App.jsx";
import Markdown from "./Markdown.jsx";

const ANA = { id: "u1", name: "Ana", email: "ana@example.com" };
let server; // "METHOD path": [status, reply], or a function of the request's body
let requests;

beforeEach(() => {
  requests = [];
  server = {
    "GET session": [200, { user: null }],
    "GET chats": [200, { chats: [] }],
    "DELETE session": [200, {}],
  };
  vi.stubGlobal("fetch", async (url, { method, body }) => {
    const key = `${method} ${url.replace("/api/", "")}`;
    requests.push([key, body && JSON.parse(body)]);
    const [status, reply] = server[key];
    return new Response(JSON.stringify(reply), { status });
  });
  vi.stubGlobal("EventSource", class {
    addEventListener() {}
    close() {}
  });
  window.history.replaceState(null, "", "/");
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("a new user registers, lands in the chat, and can sign out", async () => {
  server["POST register"] = [200, { user: ANA }];
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Create an account" }));
  await userEvent.type(screen.getByLabelText("Name"), "Ana");
  await userEvent.type(screen.getByLabelText("Email"), "ana@example.com");
  await userEvent.type(screen.getByLabelText("Password"), "correct horse");
  await userEvent.click(screen.getByRole("button", { name: "Create account" }));
  expect(await screen.findByText("What do you want to know?")).toBeTruthy();
  expect(requests).toContainEqual([
    "POST register", { name: "Ana", email: "ana@example.com", password: "correct horse" },
  ]);
  await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
});

test("a wrong password is explained and can be corrected", async () => {
  server["POST session"] = [401, { error: "Wrong email or password." }];
  render(<App />);
  await userEvent.type(await screen.findByLabelText("Email"), "ana@example.com");
  await userEvent.type(screen.getByLabelText("Password"), "wrong");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Wrong email or password.");
  server["POST session"] = [200, { user: ANA }];
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("What do you want to know?")).toBeTruthy();
});

test("an expired session goes back to the sign-in page", async () => {
  server["GET session"] = [200, { user: ANA }];
  server["GET chats"] = [401, { error: "Sign in to continue." }];
  render(<App />);
  expect(await screen.findByText(/Your session has ended/)).toBeTruthy();
});

test("asking a question opens the chat, and a ticket needs a decision", async () => {
  const ticket = { order_id: "o1", days_late: 12 };
  const chat = {
    id: "c1", title: "Escalate o1", running: false, ticket, unfinished: false, error: null,
    steps: ["[supervisor] plan"], messages: [{ role: "user", text: "Escalate o1" }],
  };
  server["GET session"] = [200, { user: ANA }];
  server["POST chats"] = [200, { id: "c1" }];
  server["GET chats/c1"] = [200, chat];
  server["POST chats/c1/decision"] = [200, {}];
  render(<App />);
  await userEvent.type(await screen.findByLabelText("Your question"), "Escalate o1{Enter}");
  await screen.findByText("Save this escalation?");
  expect(window.location.hash).toBe("#c1");
  expect(screen.getByRole("button", { name: "Send" }).disabled).toBe(true);

  const answer = { role: "assistant", text: "**Saved.**" };
  server["GET chats/c1"] = [200, { ...chat, ticket: null, messages: [...chat.messages, answer] }];
  await userEvent.click(screen.getByRole("button", { name: "Approve" }));
  expect((await screen.findByText("Saved.")).tagName).toBe("STRONG");
  expect(requests).toContainEqual([
    "POST chats/c1/decision", { order_id: "o1", approved: true, comment: "" },
  ]);
  await waitFor(() => expect(screen.getByRole("button", { name: "Send" }).disabled).toBe(false));
});

test("Markdown shows tables and lists, and never turns text into HTML", () => {
  const text = "## Late\n| State | Rate |\n|---|---|\n| AL | **21.4**<br>high |\n\n3. three\n4. four\n\n<img src=x onerror=alert(1)>\n| |\n**";
  const { container } = render(<Markdown text={text} />);
  expect(container.querySelector("h3").textContent).toBe("Late");
  expect(container.querySelector("td strong").textContent).toBe("21.4");
  expect(container.querySelector("td br")).toBeTruthy();
  expect(container.querySelector("ol").start).toBe(3);
  expect(container.querySelector("img")).toBeNull();
  expect(container.textContent).toContain("<img src=x");
});
