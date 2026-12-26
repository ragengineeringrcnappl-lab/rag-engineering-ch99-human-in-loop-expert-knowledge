import React, { useState } from "react";
import { control } from "./api.js";
import Ask from "./pages/Ask.jsx";
import Review from "./pages/Review.jsx";
import Publications from "./pages/Publications.jsx";
import Metrics from "./pages/Metrics.jsx";
import Audit from "./pages/Audit.jsx";
import ApiReference from "./pages/ApiReference.jsx";
import KnowledgeBase from "./pages/KnowledgeBase.jsx";
import CheckUnderstanding from "./pages/CheckUnderstanding.jsx";

// Demo identities from backend/data/fixtures/identities.json (synthetic, no passwords).
export const DEMO_USERS = [
  { id: "req-amara", label: "Amara Osei · Medical information specialist" },
  { id: "req-ben", label: "Ben Walker · Medical information specialist" },
  { id: "rev-okafor", label: "Dr Ada Okafor · Medical reviewer" },
  { id: "rev-lin", label: "Dr Mei Lin · Medical reviewer (Pulmora conflict)" },
  { id: "rev-osei", label: "Dr Kwame Osei · Medical reviewer (Nerolin conflict)" },
  { id: "rev-patel", label: "Dr Priya Patel · Medical reviewer (Veloxa conflict)" },
  { id: "adj-morales", label: "Sam Morales · Medical lead (adjudicator)" },
  { id: "own-kim", label: "Jordan Kim · Source owner" },
  { id: "own-lee", label: "Taylor Lee · Source owner" },
  { id: "comp-diaz", label: "Lucia Diaz · Compliance approver" },
  { id: "admin-chen", label: "Jordan Chen · Platform admin" },
  { id: "aud-park", label: "Min-jung Park · Auditor" },
];

const MENU = [
  { key: "ask", label: "Ask (requester)", icon: "?" },
  { key: "review", label: "Review queue", icon: "☰" },
  { key: "publish", label: "Publications", icon: "⇄" },
  { key: "metrics", label: "Metrics", icon: "▲" },
  { key: "audit", label: "Audit trail", icon: "⌘" },
  { key: "api", label: "API reference", icon: "</>" },
];

const KB_MENU = [
  { key: "kb-about", label: "About this Project", icon: "ⓘ" },
  { key: "kb-glossary", label: "Term Glossary", icon: "Aa" },
  { key: "kb-tools", label: "Tools & Frameworks", icon: "⚙" },
  { key: "kb-code", label: "Explain the Code", icon: "{ }" },
];

// A render error in one page shows a message instead of a blank window.
class PageBoundary extends React.Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(error) { return { error }; }
  componentDidUpdate(prev) { if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null }); }
  render() {
    if (this.state.error) return <div className="msg err">This page could not be shown: {String(this.state.error.message || this.state.error)}</div>;
    return this.props.children;
  }
}

export default function App() {
  const [view, setView] = useState("ask");
  const [userId, setUserId] = useState("req-amara");
  const [session, setSession] = useState(null);
  const [loginError, setLoginError] = useState("");
  const [menuOpen, setMenuOpen] = useState(true);

  async function signIn(id) {
    setUserId(id);
    const res = await control.login(id);
    if (res.ok) {
      setSession(res.data);
      setLoginError("");
    } else {
      setSession(null);
      setLoginError(res.data?.detail || "sign-in failed");
    }
  }

  React.useEffect(() => { signIn(userId); }, []);

  const roles = session?.roles || [];
  const can = (...wanted) => wanted.some((r) => roles.includes(r));

  function Item({ item }) {
    const active = view === item.key;
    return (
      <button className={`nav-item ${active ? "active" : ""}`} onClick={() => setView(item.key)}>
        <span className="nav-icon">{item.icon}</span>
        <span>{item.label}</span>
      </button>
    );
  }

  const kbActive = KB_MENU.some((k) => k.key === view);

  return (
    <div className={`shell ${menuOpen ? "" : "collapsed"}`}>
      <aside className="sidebar">
        <div className="brand">
          <div className="logo">HIL</div>
          <div>
            <div className="brand-title">Expert Review Hub</div>
            <div className="brand-sub">Chapter 99 · Synthetic data only</div>
          </div>
        </div>

        <nav className="menu">
          <div className="menu-label">Workspace</div>
          {MENU.map((item) => <Item key={item.key} item={item} />)}

          <div className="menu-label">Knowledge Base</div>
          <div className={`kb-group ${kbActive ? "open" : ""}`}>
            {KB_MENU.map((item) => <Item key={item.key} item={item} />)}
          </div>
        </nav>

        <div className="menu-bottom">
          <button className={`nav-item ${view === "check" ? "active" : ""}`} onClick={() => setView("check")}>
            <span className="nav-icon">✓</span>
            <span>Check My Understanding</span>
          </button>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button className="ghost" onClick={() => setMenuOpen(!menuOpen)} aria-label="toggle menu">☰</button>
          <div className="signin">
            <select value={userId} onChange={(e) => signIn(e.target.value)} aria-label="demo identity">
              {DEMO_USERS.map((u) => <option key={u.id} value={u.id}>{u.label}</option>)}
            </select>
            {session ? (
              <span className="chip">{session.display_name} · {roles.join(", ")}</span>
            ) : (
              <span className="chip warn">{loginError || "signing in…"}</span>
            )}
            <span className="chip subtle"><a href="http://localhost:8116/docs" target="_blank" rel="noreferrer">Control Swagger</a></span>
            <span className="chip subtle"><a href="http://localhost:8117/docs" target="_blank" rel="noreferrer">Data Swagger</a></span>
          </div>
        </header>

        <main className="content" key={view}>
         <PageBoundary resetKey={view}>
          {view === "ask" && <Ask session={session} />}
          {view === "review" && <Review session={session} can={can} />}
          {view === "publish" && <Publications session={session} can={can} />}
          {view === "metrics" && <Metrics session={session} />}
          {view === "audit" && <Audit session={session} />}
          {view === "api" && <ApiReference />}
          {view.startsWith("kb-") && <KnowledgeBase section={view} onNavigate={setView} />}
          {view === "check" && <CheckUnderstanding />}
         </PageBoundary>
        </main>
      </div>
    </div>
  );
}
