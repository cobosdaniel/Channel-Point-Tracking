import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Link, NavLink, Routes, Route, Navigate, useLocation, useParams } from "react-router-dom";

import Home from "./pages/Home";
import PublicView from "./pages/PublicView";
import ProtectedRoute from "./pages/ProtectedRoute";
import Footer from "./components/Footer";
import LoginModal from "./components/LoginModal";
import { apiFetch, storeSessionToken, clearSessionToken } from "./lib/apiFetch";
import "./pages/Dashboard.css";

const PrivacyPolicy = lazy(() => import("./pages/PrivacyPolicy"));
const TermsOfService = lazy(() => import("./pages/TermsOfService"));
const Dashboard = lazy(() => import("./pages/Dashboard"));

type User = {
  login: string;
  broadcaster_id: string;
};

// Smooth-scrolls to a section when the URL carries a hash (e.g. /#about),
// otherwise resets to the top on navigation. Lets the nav's About/Contact
// links point at sections of the combined Home page.
function ScrollToHash() {
  const { pathname, hash } = useLocation();

  useEffect(() => {
    if (hash) {
      const el = document.getElementById(hash.slice(1));
      if (el) {
        // Defer so the target section is mounted before we scroll.
        requestAnimationFrame(() =>
          el.scrollIntoView({ behavior: "smooth", block: "start" })
        );
        return;
      }
    }
    window.scrollTo({ top: 0, behavior: "auto" });
  }, [pathname, hash]);

  return null;
}

// Old public-view links used /view/:login — keep them working at the new /:login URL.
function LegacyPublicViewRedirect() {
  const { login } = useParams<{ login: string }>();
  return <Navigate to={`/${login ?? ""}`} replace />;
}

const dashboardPages = [
  { label: "Overview", path: "/dashboard", icon: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z" },
  { label: "Analytics", path: "/dashboard/analytics", icon: "M3 3v18h18 M8 16v-5 M13 16V5 M18 16V8" },
  { label: "History", path: "/dashboard/history", icon: "M3 4v6h6 M3 10a9 9 0 1 1 1 6 M12 7v5l3 2" },
  { label: "Settings", path: "/dashboard/settings", icon: "M3 7h3 M12 7h9 M3 17h9 M18 17h3 M6 7a3 3 0 1 0 6 0 3 3 0 1 0-6 0 M12 17a3 3 0 1 0 6 0 3 3 0 1 0-6 0" },
];

function DashboardNavigation() {
  const { section = "overview" } = useParams();
  const currentPath = section === "overview" ? "/dashboard" : `/dashboard/${section}`;
  return (
    <nav className="dashboard-nav" aria-label="Dashboard pages">
      <span className="dashboard-nav-title" aria-hidden="true">Dashboard</span>
      {dashboardPages.map(({ label, path, icon }) => (
        <Link key={path} to={path} className={currentPath === path ? "active" : ""}
          aria-current={currentPath === path ? "page" : undefined}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d={icon} />
          </svg>
          {label}
        </Link>
      ))}
    </nav>
  );
}

export default function App() {
  const API_BASE = import.meta.env.VITE_API_URL;
  const { pathname, hash } = useLocation();
  const inDashboard = pathname === "/dashboard" || pathname.startsWith("/dashboard/");

  const [user, setUser] = useState<User | null>(null);
  const [loadingAuth, setLoadingAuth] = useState(true);
  const [menuOpen, setMenuOpen] = useState(false);
  const profileTrigger = useRef<HTMLButtonElement>(null);
  const [loginModalOpen, setLoginModalOpen] = useState(false);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    const checkAuth = async () => {
      try {
        const params = new URLSearchParams(window.location.search);
        const exchangeToken = params.get("exchange_token");
        if (exchangeToken) {
          params.delete("exchange_token");
          const newSearch = params.toString();
          const newUrl = window.location.pathname + (newSearch ? `?${newSearch}` : "");
          window.history.replaceState(null, "", newUrl);

          // The backend sets a cookie (desktop) AND returns session_token in the body (iOS).
          // iOS Safari's ITP blocks cross-origin Set-Cookie, so we store the token in
          // localStorage and send it as an Authorization header on every subsequent request.
          const exchangeResp = await fetch(`${API_BASE}/auth/exchange?token=${encodeURIComponent(exchangeToken)}`, {
            method: "POST",
            credentials: "include",
          });
          if (exchangeResp.ok) {
            const exchangeData = await exchangeResp.json();
            if (exchangeData.session_token) {
              storeSessionToken(exchangeData.session_token);
            }
            // Tells the Dashboard to show the inactivity notice once for this login.
            try {
              sessionStorage.setItem("show_tracking_notice", "1");
            } catch {
              // sessionStorage unavailable — the dashboard banner still covers it
            }
          }
        }

        const response = await apiFetch("/api/me");

        if (!response.ok) {
          setUser(null);
          setLoadingAuth(false);
          return;
        }

        const data = await response.json();
        setUser(data);
      } catch (error) {
        console.error("Auth check failed:", error);
        setUser(null);
      } finally {
        setLoadingAuth(false);
      }
    };

    checkAuth();
    const handleOutsideClick = () => setMenuOpen(false);
    document.addEventListener("click", handleOutsideClick);
    return () => document.removeEventListener("click", handleOutsideClick);
  }, [API_BASE]);

  // Escape is the keyboard equivalent of the outside-click that closes the profile menu.
  useEffect(() => {
    if (!menuOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenuOpen(false);
        profileTrigger.current?.focus();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [menuOpen]);

  useEffect(() => {
    if (!deleteConfirmOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !deleting) setDeleteConfirmOpen(false);
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [deleteConfirmOpen, deleting]);

  const handleLogout = async () => {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
      clearSessionToken();
      setUser(null);
      setMenuOpen(false);
      window.location.href = "/";
    } catch (error) {
      console.error("Logout failed:", error);
    }
  };

  const handleDeleteAccount = async () => {
    setDeleting(true);
    setDeleteError(null);
    try {
      const response = await apiFetch("/api/account", { method: "DELETE" });
      if (!response.ok) {
        throw new Error(`Request failed (${response.status})`);
      }
      clearSessionToken();
      setUser(null);
      setDeleteConfirmOpen(false);
      setMenuOpen(false);
      window.location.href = "/";
    } catch (error) {
      console.error("Account deletion failed:", error);
      setDeleteError("Something went wrong deleting your account. Please try again.");
    } finally {
      setDeleting(false);
    }
  };

  const toggleMenu = (e: React.MouseEvent) => {
    e.stopPropagation();
    setMenuOpen((prev) => !prev);
  };

  const renderProfileMenu = () => {
    if (!user) return null;

    return (
      // eslint-disable-next-line jsx-a11y/no-static-element-interactions, jsx-a11y/click-events-have-key-events -- stops click-outside propagation only, not an interactive action itself
      <div
        className="profile-menu-wrapper"
        onBlur={e => {
          if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) setMenuOpen(false);
        }}
        style={{ position: "relative" }}
        onClick={(e) => e.stopPropagation()}
      >
        <button
          onClick={toggleMenu}
          className="profile-trigger"
          aria-label={`Account menu for ${user.login}`}
          ref={profileTrigger}
          aria-controls={menuOpen ? "account-actions" : undefined}
          aria-expanded={menuOpen}
          style={{
            display: "flex",
            alignItems: "center",
            gap: "10px",
            border: "1px solid rgba(255,255,255,0.12)",
            color: "var(--text)",
            padding: "5px 10px 5px 6px",
            borderRadius: "999px",
            fontSize: "14px",
            cursor: "pointer",
            fontWeight: "600",
          }}
        >
          <div
            style={{
              width: "28px",
              height: "28px",
              borderRadius: "50%",
              background: "#772ce8",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              fontWeight: "700",
              color: "var(--text)",
            }}
          >
            {user.login ? user.login.charAt(0).toUpperCase() : "U"}
          </div>
          <span>{user.login}</span>
          <span style={{ fontSize: "12px", opacity: 0.8 }}>▼</span>
        </button>

        {menuOpen && (
          <div
            className="profile-dropdown"
            id="account-actions"
            style={{
              position: "absolute",
              top: "44px",
              right: 0,
              width: "220px",
              background: "var(--paper)",
              border: "1px solid rgba(255,255,255,0.1)",
              borderRadius: "14px",
              boxShadow: "var(--card-shadow)",
              padding: "10px",
              zIndex: 1000,
            }}
          >
            <div
              style={{
                padding: "12px",
                borderBottom: "1px solid rgba(255,255,255,0.08)",
                marginBottom: "8px",
              }}
            >
              <div style={{ fontWeight: "700", color: "var(--text)" }}>{user.login}</div>
              <div style={{ fontSize: "12px", color: "var(--muted)" }}>
                Broadcaster ID: {user.broadcaster_id}
              </div>
            </div>

            <Link
              to="/dashboard"
              style={{
                display: "block",
                padding: "10px 12px",
                borderRadius: "var(--control-radius)",
                color: "var(--text)",
                textDecoration: "none",
              }}
              onClick={() => setMenuOpen(false)}
            >
              Dashboard
            </Link>

            <button
              onClick={handleLogout}
              style={{
                width: "100%",
                textAlign: "left",
                marginTop: "6px",
                padding: "10px 12px",
                borderRadius: "var(--control-radius)",
                border: "none",
                background: "transparent",
                color: "#ff8f8f",
                cursor: "pointer",
                fontWeight: "600",
              }}
            >
              Log Out
            </button>

            <button
              onClick={() => {
                setMenuOpen(false);
                setDeleteError(null);
                setDeleteConfirmOpen(true);
              }}
              style={{
                width: "100%",
                textAlign: "left",
                marginTop: "2px",
                padding: "10px 12px",
                borderRadius: "var(--control-radius)",
                border: "none",
                background: "transparent",
                color: "var(--muted)",
                cursor: "pointer",
                fontWeight: "600",
                fontSize: "13px",
              }}
            >
              Delete Account
            </button>
          </div>
        )}
      </div>
    );
  };

  const renderDeleteConfirm = () => {
    if (!deleteConfirmOpen) return null;

    return (
      // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions, jsx-a11y/click-events-have-key-events -- backdrop dismiss only; Escape is handled above and focus stays on the dialog's real buttons
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-account-title"
        style={{
          position: "fixed",
          inset: 0,
          background: "rgba(0,0,0,0.6)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          zIndex: 2000,
        }}
        onClick={() => !deleting && setDeleteConfirmOpen(false)}
      >
        {/* eslint-disable-next-line jsx-a11y/no-static-element-interactions, jsx-a11y/click-events-have-key-events -- stops click-outside propagation only, not an interactive action itself */}
        <div
          style={{
            background: "var(--paper)",
            border: "1px solid rgba(255,255,255,0.1)",
            borderRadius: "var(--card-radius)",
            padding: "var(--card-padding)",
            width: "90%",
            maxWidth: "420px",
            boxShadow: "var(--card-shadow)",
          }}
          onClick={(e) => e.stopPropagation()}
        >
          <h2 id="delete-account-title" style={{ margin: "0 0 12px", color: "var(--text)", fontSize: "18px" }}>
            Delete your account?
          </h2>
          <p style={{ color: "var(--muted)", fontSize: "14px", lineHeight: 1.5, margin: "0 0 16px" }}>
            This permanently deletes your streamer account and all data collected on your
            channel — redemption history, viewer streaks, point config, and stream sessions.
            This cannot be undone.
          </p>
          {deleteError && (
            <p style={{ color: "#ff8f8f", fontSize: "13px", margin: "0 0 12px" }}>{deleteError}</p>
          )}
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "10px" }}>
            <button
              onClick={() => setDeleteConfirmOpen(false)}
              disabled={deleting}
              style={{
                padding: "10px 16px",
                borderRadius: "var(--control-radius)",
                border: "1px solid rgba(255,255,255,0.15)",
                background: "transparent",
                color: "var(--text)",
                cursor: deleting ? "default" : "pointer",
                fontWeight: "600",
              }}
            >
              Cancel
            </button>
            <button
              onClick={handleDeleteAccount}
              disabled={deleting}
              style={{
                padding: "10px 16px",
                borderRadius: "var(--control-radius)",
                border: "none",
                background: "#bd2828",
                color: "#fff",
                cursor: deleting ? "default" : "pointer",
                fontWeight: "600",
                opacity: deleting ? 0.7 : 1,
              }}
            >
              {deleting ? "Deleting..." : "Delete Everything"}
            </button>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className={inDashboard ? "App studio" : "App"}>
      <header className="navbar">
        <Link className="brand" to="/" aria-label="Fwitz Channel Points home">Fwitz Channel Points</Link>
        <nav aria-label="Main pages">
          <ul className="header">
            <li><Link to="/" aria-current={pathname === "/" && !hash ? "page" : undefined}
              className={pathname === "/" && !hash ? "active" : ""}>Home</Link></li>
            <li><Link to="/#about" aria-current={hash === "#about" ? "location" : undefined}
              className={hash === "#about" ? "active" : ""}>About</Link></li>
            <li><Link to="/#contact" aria-current={hash === "#contact" ? "location" : undefined}
              className={hash === "#contact" ? "active" : ""}>Contact</Link></li>
            {!loadingAuth && !user && (
              <li><button className="nav-login-btn" onClick={() => setLoginModalOpen(true)}>Login</button></li>
            )}
            {!loadingAuth && user && <li><NavLink to="/dashboard">Dashboard</NavLink></li>}
          </ul>
        </nav>
        {!loadingAuth && renderProfileMenu()}
      </header>

      <ScrollToHash />

      <LoginModal open={loginModalOpen} onClose={() => setLoginModalOpen(false)} />
      {renderDeleteConfirm()}

      <div className="app-main">
        <Routes>
          <Route path="/" element={<Home isAuthenticated={!!user} />} />

          {/* About & Contact are sections of the combined Home page. */}
          <Route path="/about" element={<Navigate to="/#about" replace />} />
          <Route path="/contact" element={<Navigate to="/#contact" replace />} />
          <Route path="/login" element={<Navigate to="/" replace />} />
          <Route path="/view/:login" element={<LegacyPublicViewRedirect />} />
          <Route path="/privacy" element={<Suspense fallback={<p role="status">Loading…</p>}><PrivacyPolicy /></Suspense>} />
          <Route path="/terms" element={<Suspense fallback={<p role="status">Loading…</p>}><TermsOfService /></Suspense>} />

          <Route
            path="/dashboard/:section?"
            element={
              <ProtectedRoute loading={loadingAuth} isAuthenticated={!!user}>
                <div className="dashboard-layout">
                  <DashboardNavigation />
                  <Suspense fallback={<p role="status">Loading dashboard…</p>}>
                    <Dashboard />
                  </Suspense>
                </div>
              </ProtectedRoute>
            }
          />

          {/* Twitch-style public profile URL — must stay last so it only
              catches paths none of the routes above matched. */}
          <Route path="/:login" element={<PublicView />} />

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </div>

      <Footer />
    </div>
  );
}
