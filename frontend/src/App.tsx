import { HashRouter, Link, NavLink, Route, Routes, useLocation } from "react-router-dom";
import JournalPage from "./pages/JournalPage";
import SettingsPage from "./pages/SettingsPage";
import RecallListPage from "./pages/RecallListPage";
import ChatPage from "./pages/ChatPage";
import EntryPage from "./pages/EntryPage";
import WritePage from "./pages/WritePage";
import EditEntryPage from "./pages/EditEntryPage";
import { DraftProvider } from "./state/DraftContext";

function Nav() {
  return (
    <header className="app-header">
      <div>
        <Link to="/" className="brand">
          Logsight
        </Link>
        <p className="tagline">把半年的日记，读成一条有证据的线。</p>
      </div>
      <nav>
        <NavLink to="/">日记</NavLink>
        <NavLink to="/write">写日记</NavLink>
        <NavLink to="/recall">回忆</NavLink>
        <NavLink to="/settings">设置</NavLink>
      </nav>
    </header>
  );
}

function Shell() {
  const location = useLocation();
  const focused = location.pathname === "/write" || location.pathname.startsWith("/write/");

  return (
    <div className={focused ? "app-shell app-shell-focused" : "app-shell"}>
      {!focused && <Nav />}
      <main className={focused ? "main-focused" : undefined}>
        <Routes>
          <Route path="/" element={<JournalPage />} />
          <Route path="/write" element={<WritePage />} />
          <Route path="/write/:entryId" element={<EditEntryPage />} />
          <Route path="/recall" element={<RecallListPage />} />
          <Route path="/recall/:id" element={<ChatPage />} />
          <Route path="/entries/:id" element={<EntryPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </main>
      {!focused && (
        <footer>本地单人应用 · 日记与证据只在本机 · 不做诊断、不编造</footer>
      )}
    </div>
  );
}

export default function App() {
  return (
    <HashRouter>
      <DraftProvider>
        <Shell />
      </DraftProvider>
    </HashRouter>
  );
}
