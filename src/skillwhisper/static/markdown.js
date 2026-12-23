// Tiny, safe Markdown renderer. SKILL.md may come from third parties, so it only builds
// DOM nodes with textContent and never parses HTML.

export function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

const INLINE = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|\[([^\]]+)\]\(([^)\s]+)\)/g;
const BLOCK = /^(#{1,6}\s|```|>|\s*([-*]|\d+\.)\s|---+$)/;
const LIST_ITEM = /^\s*(?:[-*]|\d+\.)\s+/;
const TABLE_RULE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$/;

function inline(parent, text) {
  let last = 0;
  for (const m of text.matchAll(INLINE)) {
    parent.append(text.slice(last, m.index));
    last = m.index + m[0].length;
    if (m[1]) parent.append(el("code", m[1].slice(1, -1)));
    else if (m[2]) parent.append(el("strong", m[2].slice(2, -2)));
    else if (m[3]) parent.append(el("em", m[3].slice(1, -1)));
    else if (/^https?:\/\//i.test(m[5])) {
      const a = el("a", m[4]);
      a.href = m[5];
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      parent.append(a);
    } else parent.append(m[4]);
  }
  parent.append(text.slice(last));
  return parent;
}

const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

function tableRow(line, tag) {
  const tr = el("tr");
  tr.append(...cells(line).map((c) => inline(el(tag), c)));
  return tr;
}

export function markdown(source) {
  const root = document.createDocumentFragment();
  let text = source.replace(/\r\n?/g, "\n");
  const front = /^---\n([\s\S]*?)\n---\n?/.exec(text);
  if (front) {
    root.append(el("pre", front[1], "frontmatter"));
    text = text.slice(front[0].length);
  }
  const lines = text.split("\n");
  let i = 0;
  const takeWhile = (test) => {
    const taken = [];
    while (i < lines.length && test(lines[i])) taken.push(lines[i++]);
    return taken;
  };
  while (i < lines.length) {
    const line = lines[i];
    const heading = /^(#{1,6})\s+(.*)/.exec(line);
    if (!line.trim()) i++;
    else if (line.startsWith("```")) {
      i++;
      root.append(el("pre", takeWhile((l) => !l.startsWith("```")).join("\n")));
      i++;
    } else if (heading) {
      root.append(inline(el("h" + Math.min(heading[1].length + 2, 6)), heading[2]));
      i++;
    } else if (/^---+$/.test(line)) {
      root.append(el("hr"));
      i++;
    } else if (line.includes("|") && TABLE_RULE.test(lines[i + 1] || "")) {
      const table = el("table");
      table.append(tableRow(line, "th"));
      i += 2;
      table.append(...takeWhile((l) => l.includes("|")).map((l) => tableRow(l, "td")));
      root.append(table);
    } else if (line.startsWith(">")) {
      const quote = takeWhile((l) => l.startsWith(">")).map((l) => l.replace(/^>\s?/, ""));
      root.append(inline(el("blockquote"), quote.join(" ")));
    } else if (LIST_ITEM.test(line)) {
      const list = el(/^\s*\d/.test(line) ? "ol" : "ul");
      const items = takeWhile((l) => LIST_ITEM.test(l));
      list.append(...items.map((l) => inline(el("li"), l.replace(LIST_ITEM, ""))));
      root.append(list);
    } else {
      i++;
      const rest = takeWhile((l) => l.trim() && !BLOCK.test(l) && !l.includes("|"));
      root.append(inline(el("p"), [line, ...rest].join(" ")));
    }
  }
  return root;
}
