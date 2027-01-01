// Turns the Markdown an LLM writes into page elements. Text is only ever added as text,
// never as HTML, so nothing in an answer can run code in the page.

export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function inline(text) {
  const parts = [];
  const pattern = /\*\*(.+?)\*\*|`([^`]+)`|(?<![\w*])\*([^*\s](?:[^*]*[^*\s])?)\*(?![\w*])/g;
  let end = 0;
  for (const match of text.matchAll(pattern)) {
    parts.push(text.slice(end, match.index));
    if (match[1] !== undefined) parts.push(el("strong", {}, ...inline(match[1])));
    else if (match[2] !== undefined) parts.push(el("code", {}, match[2]));
    else parts.push(el("em", {}, ...inline(match[3])));
    end = match.index + match[0].length;
  }
  parts.push(text.slice(end));
  return parts.filter((part) => part !== "");
}

function withBreaks(text) {
  // LLMs write <br> inside table cells, where Markdown has no line breaks.
  return text
    .split(/<br\s*\/?>|\n/i)
    .flatMap((line, i) => (i ? [el("br"), ...inline(line)] : inline(line)));
}

const cells = (line) =>
  line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
const isDivider = (line) => /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(line ?? "") && line.includes("-");
const isTable = (lines, i) => lines[i].includes("|") && (lines[i + 1] ?? "").includes("|") && isDivider(lines[i + 1]);
const ITEM = /^\s*(?:[-*•]|(\d+)[.)])\s+(.*)$/;

export function markdown(text) {
  const out = document.createDocumentFragment();
  const lines = text.replace(/\r/g, "").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (!line.trim() || /^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      i += 1;
    } else if (line.trim().startsWith("```")) {
      const code = [];
      for (i += 1; i < lines.length && !lines[i].trim().startsWith("```"); i += 1) code.push(lines[i]);
      i += 1;
      out.append(el("pre", {}, code.join("\n")));
    } else if (heading) {
      out.append(el("h3", {}, ...inline(heading[1])));
      i += 1;
    } else if (isTable(lines, i)) {
      const width = cells(line).length;
      const row = (tag, values) =>
        el("tr", {}, ...Array.from({ length: width }, (_, c) => el(tag, {}, ...withBreaks(values[c] ?? ""))));
      const body = el("tbody");
      const head = el("thead", {}, row("th", cells(line)));
      for (i += 2; i < lines.length && lines[i].includes("|"); i += 1) body.append(row("td", cells(lines[i])));
      out.append(el("div", { className: "table" }, el("table", {}, head, body)));
    } else if (ITEM.test(line)) {
      const number = line.match(ITEM)[1];
      const list = el(number ? "ol" : "ul");
      if (number) list.start = Number(number);
      for (; i < lines.length && ITEM.test(lines[i]) && !!lines[i].match(ITEM)[1] === !!number; i += 1)
        list.append(el("li", {}, ...inline(lines[i].match(ITEM)[2])));
      out.append(list);
    } else {
      const paragraph = [];
      while (
        i < lines.length && lines[i].trim() && !isTable(lines, i) && !ITEM.test(lines[i]) &&
        !/^(#{1,6}\s|\s*```)/.test(lines[i])
      ) paragraph.push(lines[i++].trim());
      // A line such as "| |" or "**" that fits nothing above must still move on.
      if (!paragraph.length) paragraph.push(lines[i++]);
      out.append(el("p", {}, ...withBreaks(paragraph.join("\n"))));
    }
  }
  return out;
}
