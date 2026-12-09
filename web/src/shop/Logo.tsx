export function Logo({ name = "Ключница" }: { name?: string }) {
  return (
    <a className="logo" href="/">
      <img src="/brand/logo-64.png" width="30" height="30" alt="" />
      <span>{name}</span>
    </a>
  );
}
