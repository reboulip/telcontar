// The part of Markdown a model's answer uses: paragraphs, headings, lists, code, bold, italic.
// It only makes elements from text: no HTML is read, no link is made.
const INLINE = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/;

const inline = (text) =>
  text.split(INLINE).map((part, i) => {
    if (i % 2 === 0) return part;
    if (part[0] === "`") return <code key={i}>{part.slice(1, -1)}</code>;
    if (part.startsWith("**")) return <strong key={i}>{part.slice(2, -2)}</strong>;
    return <em key={i}>{part.slice(1, -1)}</em>;
  });

export function blocksOf(text) {
  const blocks = [];
  const last = (kind) => (blocks.at(-1)?.kind === kind ? blocks.at(-1) : null);
  let code = null;
  for (const line of text.split("\n")) {
    if (line.trimStart().startsWith("```")) {
      if (code) code = null;
      else blocks.push((code = { kind: "pre", lines: [] }));
      continue;
    }
    if (code) {
      code.lines.push(line);
      continue;
    }
    const [, bullet, item] = line.match(/^\s*([-*•]|\d+[.)])\s+(.*)$/) || [];
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (!line.trim()) blocks.push({ kind: "" });
    else if (heading) blocks.push({ kind: "h3", lines: [heading[1]] });
    else if (bullet) {
      const kind = /\d/.test(bullet) ? "ol" : "ul";
      // a blank line between two items does not end their list
      if (blocks.at(-1)?.kind === "" && blocks.at(-2)?.kind === kind) blocks.pop();
      if (last(kind)) last(kind).lines.push(item);
      else blocks.push({ kind, lines: [item], start: Number.parseInt(bullet, 10) || undefined });
    } else if (last("p")) last("p").lines.push(line);
    else blocks.push({ kind: "p", lines: [line] });
  }
  return blocks.filter((block) => block.kind);
}

export function Markdown({ text }) {
  return (
    <div class="prose" dir="auto">
      {blocksOf(text).map(({ kind: Kind, lines, start }, i) => {
        if (Kind === "pre")
          return (
            <pre key={i}>
              <code>{lines.join("\n")}</code>
            </pre>
          );
        if (Kind === "ul" || Kind === "ol")
          return (
            <Kind key={i} start={Kind === "ol" ? start : undefined}>
              {lines.map((line, n) => (
                <li key={n}>{inline(line)}</li>
              ))}
            </Kind>
          );
        return <Kind key={i}>{lines.flatMap((line, n) => (n ? [<br key={`b${n}`} />, ...inline(line)] : inline(line)))}</Kind>;
      })}
    </div>
  );
}
