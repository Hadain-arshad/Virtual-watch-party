import { useEffect, useState } from "react";
import { getActivityLogs } from "../api";
import "./Logs.css";

const reactionStyles = {
    Laughing: "log-reaction-laughing",
    Cheering: "log-reaction-cheering",
    Surprise: "log-reaction-surprise",
    Crying: "log-reaction-crying",
};

function formatTime(value) {
    if (!value) return "Today";
    const date = new Date(value);
    return `${date.toLocaleDateString([], { month: "short", day: "numeric" })} · ${date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
}

function formatEventDate(value) {
    if (!value) return "Date to be confirmed";
    return new Date(value).toLocaleString([], {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
    });
}

function formatDuration(minutes) {
    return `${minutes || 0} min`;
}

function Logs({ onBack, onEvents, onFriends, onReplayReaction }) {
    const [movies, setMovies] = useState([]);
    const [selectedMovie, setSelectedMovie] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");

    useEffect(() => {
        const token = localStorage.getItem("watch-party-token");
        getActivityLogs(token)
            .then((result) => {
                setMovies(result.movies || []);
            })
            .catch((requestError) => setError(requestError.message))
            .finally(() => setLoading(false));
    }, []);

    const totalMinutes = movies.reduce((total, movie) => total + (movie.duration_minutes || 0), 0);
    const totalClips = movies.reduce((total, movie) => total + (movie.clips || 0), 0);

    return (
        <main className="dashboard-shell">
            <section className="dashboard-phone log-phone" aria-label="Reaction logs">
                <div className="dashboard-topbar">
                    <span className="time">9:41</span>
                    <div className="status-icons" aria-label="Device status"><span>◔</span><span>◉</span></div>
                </div>

                <header className="log-header">
                    <button className="log-back" type="button" onClick={() => selectedMovie ? setSelectedMovie(null) : onBack()} aria-label={selectedMovie ? "Back to event logs" : "Back to dashboard"}>‹</button>
                    <h1>{selectedMovie ? selectedMovie.title : "Logs"}</h1>
                    <span className="log-header-mark" aria-hidden="true">◷</span>
                </header>

                <div className="log-screen-content">
                    {loading ? <p className="log-message">Loading your watch logs...</p> : error ? <p className="log-message log-error">{error}</p> : (
                        <>
                            {selectedMovie ? (
                                <section className="log-detail-view" aria-label={`${selectedMovie.title} reactions`}>
                                    <div className="log-detail-meta">
                                        <span>{selectedMovie.membership} · Hosted by {selectedMovie.host || "Unknown"}</span>
                                        <span>{formatEventDate(selectedMovie.watched_at)}</span>
                                    </div>
                                    <div className="log-section-title"><h2>Reaction Logs ({selectedMovie.reactions.length})</h2><span>TIME</span></div>
                                    {selectedMovie.reactions.length ? selectedMovie.reactions.map((reaction, index) => (
                                        <button
                                            className="log-reaction-row"
                                            key={`${reaction.user_name}-${reaction.type}-${index}`}
                                            type="button"
                                            disabled={!selectedMovie.video_url}
                                            title={selectedMovie.video_url ? "Replay this moment" : "Sample reaction has no movie video"}
                                            onClick={() => onReplayReaction(selectedMovie, reaction)}
                                        >
                                            <div className={`log-person-avatar log-avatar-${index % 4}`}>{reaction.user_name.split(" ").map((part) => part[0]).slice(0, 2).join("")}</div>
                                            <div className="log-reaction-copy">
                                                <strong>{reaction.user_name}</strong>
                                                <span>{reaction.type}</span>
                                            </div>
                                            <time>{formatTime(reaction.created_at).split(" · ").at(-1)}</time>
                                            <span className={`log-reaction-pill ${reactionStyles[reaction.type] || ""}`}>{reaction.type}</span>
                                        </button>
                                    )) : <p className="log-empty">No reactions saved for this event yet.</p>}
                                </section>
                            ) : movies.length ? (
                                <>
                                    <section className="log-stats" aria-label="Event totals">
                                        <div><strong>{movies.length}</strong><span>Events</span></div>
                                        <div><strong>{totalMinutes}</strong><span>Minutes</span></div>
                                        <div><strong>{totalClips}</strong><span>Clips</span></div>
                                    </section>

                                    <section className="log-event-list" aria-label="Events">
                                        {movies.map((movie) => (
                                            <button className="log-event-card" key={movie.id} type="button" onClick={() => setSelectedMovie(movie)}>
                                                <div className="log-event-card-heading">
                                                    <h2>{movie.title}</h2>
                                                    <span className={`log-membership ${movie.membership === "Joined" ? "joined" : "hosted"}`}>{movie.membership}</span>
                                                </div>
                                                <p className="log-event-description">{movie.description || "Watch party"}</p>
                                                <p className="log-event-host">Hosted by {movie.host || "Unknown"}</p>
                                                <time className="log-event-date">{formatEventDate(movie.watched_at)}</time>
                                                <div className="log-event-metadata">
                                                    <span>◴ &nbsp;{formatDuration(movie.duration_minutes)}</span>
                                                    <span>⌁ &nbsp;{movie.clips || 0} clips</span>
                                                    <span className="log-event-status">{movie.status || "Ended"}</span>
                                                </div>
                                            </button>
                                        ))}
                                    </section>
                                </>
                            ) : <p className="log-message">No movie logs yet.</p>}
                        </>
                    )}
                </div>

                <footer className="dashboard-footer log-footer" aria-label="Main navigation">
                    <button className="nav-item" type="button" onClick={onEvents}>
                        <span className="nav-icon">⌂</span>
                        <span>Events</span>
                    </button>
                    <button className="nav-item" type="button" onClick={onFriends}>
                        <span className="nav-icon">◍</span>
                        <span>Friends</span>
                    </button>
                    <button className="nav-item active" type="button" aria-current="page">
                        <span className="nav-icon">◷</span>
                        <span>Logs</span>
                    </button>
                </footer>

            </section>
        </main>
    );
}

export default Logs;