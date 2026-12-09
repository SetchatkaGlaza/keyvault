/**
 * Обложка товара. cover — имя встроенной обложки (web/public/covers/<имя>.webp) или путь к загруженной в админке
 * (/api/media/covers/…). Под картинкой — градиент в тон: виден, пока картинка грузится, и в режиме fit по краям.
 */
const G: Record<string, [string, string]> = {
  star: ["#1d2b6e", "#090d26"], "star-dlx": ["#3a1d5e", "#0d0821"], shield: ["#12624f", "#08261f"],
  office: ["#1e4f9a", "#0c1f42"], gift: ["#a8326e", "#3d0f2a"], vpn: ["#0f6d78", "#06262b"],
  cloud: ["#3f7fd0", "#163a6b"], presets: ["#d96b3b", "#5c1f3e"], finmodel: ["#2f7d43", "#0f2f1a"],
};
export const BUILTIN_COVERS = Object.keys(G);

export function coverSrc(cover: string): string {
  if (cover.startsWith("/api/media/covers/")) return cover;
  return G[cover] ? `/covers/${cover}.webp` : "";
}

/** fit — вписать целиком (в модалке ячейка выше обложки, и при обрезке пропадала лента DELUXE); поля заливаем тем же градиентом. */
export function Cover({ cover, className = "", title = "", fit = false }: { cover: string; className?: string; title?: string; fit?: boolean }) {
  const [a, b] = G[cover] ?? ["#2a3448", "#10151f"];
  const id = `cg-${cover.replace(/[^a-z0-9-]/gi, "")}`;
  const src = coverSrc(cover);
  return (
    <svg className={className} viewBox="0 0 320 200" role="img" aria-label={title} preserveAspectRatio={fit ? "xMidYMid meet" : "xMidYMid slice"}
      style={fit ? { background: `linear-gradient(135deg, ${a}, ${b})` } : undefined}>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor={a} />
          <stop offset="1" stopColor={b} />
        </linearGradient>
      </defs>
      <rect width="320" height="200" fill={`url(#${id})`} />
      {src && <image href={src} width="320" height="200" preserveAspectRatio="xMidYMid slice" />}
      {cover === "star-dlx" && <>
        <path d="M320 0H196l24 28h100z" fill="#e3a93b" />
        <text x="308" y="19" fontSize="13" fontWeight="800" fill="#2a1600" letterSpacing="2" textAnchor="end">DELUXE</text>
      </>}
    </svg>
  );
}
