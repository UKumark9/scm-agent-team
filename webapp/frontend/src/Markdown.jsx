// Turns the Markdown an LLM writes into page elements. Text is only ever added as text,
// never as HTML, so nothing in an answer can run code in the page.

import { Fragment, memo } from "react";

function inline(text) {
  const parts = [];
  const pattern = /\*\*(.+?)\*\*|`([^`]+)`|(?<![\w*])\*([^*\s](?:[^*]*[^*\s])?)\*(?![\w*])/g;
  let end = 0;
  for (const match of text.matchAll(pattern)) {
    parts.push(text.slice(end, match.index));
    const key = match.index;
    if (match[1] !== undefined) parts.push(<strong key={key}>{inline(match[1])}</strong>);
    else if (match[2] !== undefined) parts.push(<code key={key}>{match[2]}</code>);
    else parts.push(<em key={key}>{inline(match[3])}</em>);
    end = match.index + match[0].length;
  }
  parts.push(text.slice(end));
  return parts;
}

function withBreaks(text) {
  // LLMs write <br> inside table cells, where Markdown has no line breaks.
  return text.split(/<br\s*\/?>|\n/i).map((line, i) => (
    <Fragment key={i}>{i > 0 && <br />}{inline(line)}</Fragment>
  ));
}

const cells = (line) =>
  line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());
const isDivider = (line) => /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(line ?? "") && line.includes("-");
const isTable = (lines, i) => lines[i].includes("|") && (lines[i + 1] ?? "").includes("|") && isDivider(lines[i + 1]);
const ITEM = /^\s*(?:[-*•]|(\d+)[.)])\s+(.*)$/;

function Table({ head, rows }) {
  const columns = head.map((_, i) => i); // every row gets as many cells as the heading
  return (
    <div className="table">
      <table>
        <thead><tr>{columns.map((c) => <th key={c}>{withBreaks(head[c])}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r}>{columns.map((c) => <td key={c}>{withBreaks(row[c] ?? "")}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function blocks(text) {
  const out = [];
  const lines = text.replace(/\r/g, "").split("\n");
  let i = 0;
  while (i < lines.length) {
    const key = i;
    const line = lines[i];
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (!line.trim() || /^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      i += 1;
    } else if (line.trim().startsWith("```")) {
      const code = [];
      for (i += 1; i < lines.length && !lines[i].trim().startsWith("```"); i += 1) code.push(lines[i]);
      i += 1;
      out.push(<pre key={key}>{code.join("\n")}</pre>);
    } else if (heading) {
      out.push(<h3 key={key}>{inline(heading[1])}</h3>);
      i += 1;
    } else if (isTable(lines, i)) {
      const rows = [];
      for (i += 2; i < lines.length && lines[i].includes("|"); i += 1) rows.push(cells(lines[i]));
      out.push(<Table key={key} head={cells(line)} rows={rows} />);
    } else if (ITEM.test(line)) {
      const number = line.match(ITEM)[1];
      const items = [];
      for (; i < lines.length && ITEM.test(lines[i]) && !!lines[i].match(ITEM)[1] === !!number; i += 1)
        items.push(<li key={i}>{inline(lines[i].match(ITEM)[2])}</li>);
      out.push(number ? <ol key={key} start={Number(number)}>{items}</ol> : <ul key={key}>{items}</ul>);
    } else {
      const paragraph = [];
      while (
        i < lines.length && lines[i].trim() && !isTable(lines, i) && !ITEM.test(lines[i]) &&
        !/^(#{1,6}\s|\s*```)/.test(lines[i])
      ) paragraph.push(lines[i++].trim());
      // A line such as "| |" or "**" that fits nothing above must still move on.
      if (!paragraph.length) paragraph.push(lines[i++]);
      out.push(<p key={key}>{withBreaks(paragraph.join("\n"))}</p>);
    }
  }
  return out;
}

export default memo(function Markdown({ text }) {
  return blocks(text);
});
