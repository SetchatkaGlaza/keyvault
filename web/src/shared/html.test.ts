import { describe, expect, it } from "vitest";
import { safeHtml } from "./html";

describe("safeHtml", () => {
  it("оставляет разметку Telegram", () => {
    expect(safeHtml("<b>Плед</b> — 8 900 ₽\nстрока")).toBe("<b>Плед</b> — 8 900 ₽<br>строка");
  });
  it("экранирует скрипты и атрибуты", () => {
    const out = safeHtml('<img src=x onerror=alert(1)><script>alert(1)</script><b onclick="x">t</b>');
    expect(out).not.toMatch(/<img|<script|<b\s/);
    expect(out).not.toContain("</b>");
  });
  it("пропускает только http/tg ссылки", () => {
    expect(safeHtml('<a href="https://t.me/x">t</a>')).toContain('href="https://t.me/x"');
    expect(safeHtml('<a href="javascript:alert(1)">t</a>')).not.toContain("<a href");
  });
});
