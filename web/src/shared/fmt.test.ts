import { describe, expect, it } from "vitest";
import { bytes, money, plural, splitLinks } from "./fmt";

describe("fmt", () => {
  it("деньги и звёзды", () => {
    expect(money(1290).replace(/\s/g, " ")).toBe("1 290 ₽");
    expect(money(750, "XTR").replace(/\s/g, " ")).toBe("750 ⭐");
  });
  it("склонения", () => {
    expect(plural(1, "ключ", "ключа", "ключей")).toBe("ключ");
    expect(plural(3, "ключ", "ключа", "ключей")).toBe("ключа");
    expect(plural(11, "ключ", "ключа", "ключей")).toBe("ключей");
    expect(plural(22, "ключ", "ключа", "ключей")).toBe("ключа");
  });
  it("размер файла", () => {
    expect(bytes(20309)).toBe("20 КБ");
    expect(bytes(3 * 1024 * 1024)).toBe("3,0 МБ");
  });
  it("ссылки в данных доступа: http — кликабельно, прочие схемы — текстом", () => {
    const parts = splitLinks("Код: ABC\nПодключение: https://vpn.example/c/1 или vless://x@y");
    expect(parts.filter((p) => p.href).map((p) => p.href)).toEqual(["https://vpn.example/c/1"]);
    expect(parts.map((p) => p.t).join("")).toContain("vless://x@y");
  });
});
