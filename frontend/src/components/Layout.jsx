import { NavLink, Outlet } from "react-router";
import { api } from "../api.js";
import { usePolling } from "../hooks/usePolling.js";

const NAV = [
  { to: "/", label: "Health", end: true },
  { to: "/incidents", label: "Incidents" },
  { to: "/config", label: "Config" },
];

function Logo() {
  return (
    <svg viewBox="0 0 32 32" className="h-7 w-7" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="#0f172a" />
      <path
        d="M5 17h6l3-7 4 13 3-6h6"
        stroke="#34d399"
        strokeWidth="2.5"
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export default function Layout() {
  const { data: summary } = usePolling(() => api.summary(), [], 5000);
  const active = summary ? summary.open_incidents + summary.acknowledged_incidents : 0;

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center gap-8 px-6 py-3">
          <NavLink to="/" className="flex items-center gap-2.5">
            <Logo />
            <span className="text-base font-semibold tracking-tight">Pipeline Doctor</span>
          </NavLink>
          <nav className="flex items-center gap-1">
            {NAV.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                    isActive ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"
                  }`
                }
              >
                {item.label}
                {item.to === "/incidents" && active > 0 && (
                  <span className="ml-2 rounded-full bg-rose-500 px-1.5 py-0.5 text-[11px] font-semibold text-white">
                    {active}
                  </span>
                )}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto hidden items-center gap-2 text-xs text-slate-500 sm:flex">
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" />
            </span>
            Live, refreshes every 5s
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-6 py-8">
        <Outlet />
      </main>
    </div>
  );
}
