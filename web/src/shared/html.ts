// Telegram parse_mode=HTML: разрешены b, i, u, s, code, pre, a[href], blockquote, tg-spoiler. Всё прочее экранируется.
// Закрывающий тег пропускается, только если он закрывает открытый; незакрытые теги закрываются в конце.
const ALLOWED = /^<(\/?)(b|strong|i|em|u|ins|s|strike|del|code|pre|blockquote|tg-spoiler)>$/i;

export function safeHtml(src: string): string {
  const esc = (t: string) => t.replace(/&(?!(amp|lt|gt|quot|#\d+);)/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const open: string[] = [];
  const tag = (n: string) => (n === "tg-spoiler" ? 'span class="spoiler"' : n);
  const out = src.split(/(<[^>]{1,200}>)/g).map((part) => {
    if (!part.startsWith("<")) return esc(part).replace(/\n/g, "<br>");
    const m = part.match(ALLOWED);
    const a = part.match(/^<a\s+href="([^"]+)">$/i);
    if (m) {
      const name = m[2].toLowerCase();
      if (!m[1]) { open.push(name); return `<${tag(name)}>`; }
      if (open[open.length - 1] === name) { open.pop(); return `</${name === "tg-spoiler" ? "span" : name}>`; }
      return esc(part);
    }
    if (a && /^(https?:|tg:)/.test(a[1])) { open.push("a"); return `<a href="${a[1].replace(/"/g, "")}" target="_blank" rel="noopener">`; }
    if (/^<\/a>$/i.test(part) && open[open.length - 1] === "a") { open.pop(); return "</a>"; }
    return esc(part);
  });
  while (open.length) { const n = open.pop()!; out.push(`</${n === "tg-spoiler" ? "span" : n}>`); }
  return out.join("");
}
