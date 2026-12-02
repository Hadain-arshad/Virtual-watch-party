import { useState } from "react";
import Login from "./Pages/Login";
import Signup from "./Pages/Signup";
import Dashboard from "./Pages/Dashboard";
import Notifications from "./Pages/Notifications";
import CreateEvent from "./Pages/CreateEvent";
import EventDetails from "./Pages/EventDetails";
import Settings from "./Pages/Settings";
import Friends from "./Pages/Friends";
import FriendDetails from "./Pages/FriendDetails";
import MoviePlayer from "./Pages/MoviePlayer";
import Logs from "./Pages/Logs";
import Profile from "./Pages/Profile";
import { createWatchEvent, joinWatchEvent } from "./api";
import "./App.css";

function App() {
    const [screen, setScreen] = useState("login");
    const [user, setUser] = useState(null);
    const [selectedEvent, setSelectedEvent] = useState(null);
    const [selectedFriend, setSelectedFriend] = useState(null);
    const [replayTime, setReplayTime] = useState(0);
    const [replayingReaction, setReplayingReaction] = useState(false);

    function handleAuthenticated(result) {
        localStorage.setItem("watch-party-token", result.token);
        setUser(result.user);
        setScreen("dashboard");
    }

    function signOut() {
        localStorage.removeItem("watch-party-token");
        setUser(null);
        setScreen("login");
    }

    function openEventDetails(event) {
        setSelectedEvent(event);
        setReplayTime(0);
        setReplayingReaction(false);
        setScreen("event-details");
    }

    function replayReaction(movie, reaction) {
        setSelectedEvent({ id: movie.id, title: movie.title, videoUrl: movie.video_url });
        setReplayTime(reaction.playback_time_seconds || 0);
        setReplayingReaction(true);
        setScreen("movie-player");
    }

    function openFriendDetails(friend) {
        setSelectedFriend(friend);
        setScreen("friend-details");
    }

    async function createEvent(formData) {
        const token = localStorage.getItem("watch-party-token");
        await createWatchEvent(formData, token);
        setScreen("dashboard");
    }

    async function joinEvent(event) {
        const token = localStorage.getItem("watch-party-token");
        await joinWatchEvent(event.id, token);
    }

    if (screen === "dashboard" && user) {
        return <Dashboard user={user} onSignOut={signOut} onNotifications={() => setScreen("notifications")} onSettings={() => setScreen("settings")} onCreateEvent={() => setScreen("create-event")} onOpenEvent={openEventDetails} onFriends={() => setScreen("friends")} onLogs={() => setScreen("logs")} onProfile={() => setScreen("profile")} />;
    }

    if (screen === "logs" && user) {
        return <Logs onBack={() => setScreen("dashboard")} onEvents={() => setScreen("dashboard")} onFriends={() => setScreen("friends")} onReplayReaction={replayReaction} />;
    }

    if (screen === "profile" && user) {
        return <Profile user={user} onEvents={() => setScreen("dashboard")} onFriends={() => setScreen("friends")} onSettings={() => setScreen("settings")} onLogs={() => setScreen("logs")} />;
    }

    if (screen === "notifications" && user) {
        return <Notifications onBack={() => setScreen("dashboard")} onFriends={() => setScreen("friends")} />;
    }

    if (screen === "settings" && user) {
        return <Settings onBack={() => setScreen("dashboard")} onSignOut={signOut} />;
    }

    if (screen === "friends" && user) {
        return <Friends onBack={() => setScreen("dashboard")} onOpenFriend={openFriendDetails} />;
    }

    if (screen === "friend-details" && user && selectedFriend) {
        return <FriendDetails friend={selectedFriend} onBack={() => setScreen("friends")} />;
    }

    if (screen === "create-event" && user) {
        return <CreateEvent onBack={() => setScreen("dashboard")} onCreate={createEvent} />;
    }

    if (screen === "event-details" && user && selectedEvent) {
        return <EventDetails event={selectedEvent} onBack={() => setScreen("dashboard")} onJoinEvent={joinEvent} onWatchMovie={() => setScreen("movie-player")} />;
    }

    if (screen === "movie-player" && user) {
        return <MoviePlayer event={selectedEvent} initialTime={replayTime} synchronize={!replayingReaction} onBack={() => setScreen(replayingReaction ? "logs" : "dashboard")} />;
    }

    if (screen === "signup") {
        return <Signup setScreen={setScreen} onAuthenticated={handleAuthenticated} />;
    }

    return <Login setScreen={setScreen} onAuthenticated={handleAuthenticated} />;
}

export default App;