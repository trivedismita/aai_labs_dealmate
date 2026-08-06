const routes = [
  ["/auth/signup", "Signup"],
  ["/auth/login", "Login"],
  ["/onboarding", "Onboarding"],
  ["/profile", "Profile"],
  ["/submit", "Submit deal"],
  ["/feed", "Feed"],
  ["/alerts", "Alerts"],
];

export default function HomePage() {
  return (
    <main>
      <section className="card">
        <h1>Dealmate feature scaffold</h1>
        <p className="muted">
          Thin Next routes point to feature-owned frontend modules under <code>features/</code>.
        </p>
        <nav aria-label="Primary routes" className="grid">
          {routes.map(([href, label]) => (
            <a key={href} href={href}>
              {label}
            </a>
          ))}
        </nav>
      </section>
    </main>
  );
}
