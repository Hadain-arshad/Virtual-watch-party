import { useEffect, useState } from "react";
import { API_URL, getProfileSummary } from "../api";
import "./Profile.css";

function Profile({ user, onEvents, onFriends, onSettings, onLogs }) {
    const [summary, setSummary] = useState({ events: 0, friends: 0, reactions: 0 });
    const [loading, setLoading] = useState(true);
    const initials = (user?.full_name || "User").split(" ").map((part) => part[0]).slice(0, 2).join("").toUpperCase();
    const pictureUrl = user?.profile_picture ? `${API_URL}/uploads/${encodeURIComponent(user.profile_picture)}` : "";

    useEffect(() => {
        const token = localStorage.getItem("watch-party-token");
        getProfileSummary(token)
            .then((data) => setSummary(data))
            .catch(() => setSummary({ events: 0, friends: 0, reactions: 0 }))
            .finally(() => setLoading(false));
    }, []);

    return (
        <main className="dashboard-shell">
            <section className="dashboard-phone profile-phone" aria-label="Profile">
                <div className="dashboard-topbar">
                    <span className="time">9:41</span>
                    <div className="status-icons" aria-label="Device status"><span>◔</span><span>◉</span></div>
                </div>

                <header className="profile-header"><h1>Profile</h1><button type="button" onClick={onSettings} aria-label="Open settings">⚙</button></header>

                <section className="profile-identity">
                    <div className="profile-avatar">{initials}{pictureUrl && <img src={pictureUrl} alt="" onError={(event) => { event.currentTarget.style.display = "none"; }} />}</div>
                    <h2>{user?.full_name || "User"}</h2>
                    <p>{user?.email || ""}</p>
                </section>

                <section className="profile-stats" aria-label="Account activity">
                    <div><strong>{loading ? "–" : summary.events}</strong><span>Events</span></div>
                    <div><strong>{loading ? "–" : summary.friends}</strong><span>Friends</span></div>
                    <div><strong>{loading ? "–" : summary.reactions}</strong><span>Reactions</span></div>
                </section>

                <nav className="profile-links" aria-label="Profile menu">
                    <button type="button" onClick={onEvents}><span className="profile-link-icon">▣</span><strong>My Events</strong><span className="profile-link-arrow">›</span></button>
                    <button type="button" onClick={onSettings}><span className="profile-link-icon">⚙</span><strong>Account Settings</strong><span className="profile-link-arrow">›</span></button>
                    <button type="button" onClick={onLogs}><span className="profile-link-icon">◷</span><strong>Reaction History</strong><span className="profile-link-arrow">›</span></button>
                </nav>

                <footer className="dashboard-footer profile-footer">
                    <button className="nav-item" type="button" onClick={onEvents}><span className="nav-icon">⌂</span><span>Events</span></button>
                    <button className="nav-item" type="button" onClick={onFriends}><span className="nav-icon">◍</span><span>Friends</span></button>
                </footer>
            </section>
        </main>
    );
}

export default Profile;