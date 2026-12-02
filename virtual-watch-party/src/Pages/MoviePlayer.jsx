
import { useEffect, useRef, useState } from "react";
import { API_URL, saveEventDuration, saveWatchReaction } from "../api";
import "./MoviePlayer.css";

const participants = [
    { name: "You (Host)", status: "Host", initial: "Y" },
    { name: "Sarah Khan", status: "Online", initial: "S" },
    { name: "Ahmed Raza", status: "Online", initial: "A" },
    { name: "Hina Malik", status: "Online", initial: "H" },
    { name: "Usman Ali", status: "Online", initial: "U" },
];

export default function MoviePlayer({
    event,
    initialTime = 0,
    synchronize = true,
    onBack,
}) {
    const videoRef = useRef(null);
    const socketRef = useRef(null);
    const pendingRemoteStateRef = useRef(null);
    const pendingOutboundStateRef = useRef(null);
    const applyRemotePlaybackRef = useRef(null);

    const videoUrl = event?.videoUrl || event?.video_url || "";
    const eventId = event?.id;
    const title = event?.title || "Watch Party";

    const [isPlaying, setIsPlaying] = useState(false);
    const [isMuted, setIsMuted] = useState(false);
    const [currentTime, setCurrentTime] = useState(0);
    const [duration, setDuration] = useState(0);
    const [playbackRate, setPlaybackRate] = useState("1");

    const [micOn, setMicOn] = useState(true);
    const [cameraOn, setCameraOn] = useState(true);

    // Participant mute states
    const [mutedParticipants, setMutedParticipants] = useState({});

    const [reactionStatus, setReactionStatus] = useState(
        "Detected Reactions will appear here"
    );

    const [savingReaction, setSavingReaction] = useState(false);
    const [videoError, setVideoError] = useState("");
    const [connectionStatus, setConnectionStatus] = useState("Connecting");

    const sendPlaybackState = (playing, time, speed = Number(playbackRate)) => {
        const video = videoRef.current;
        const message = {
            type: "playback",
            current_time: Number.isFinite(time) ? time : video?.currentTime || 0,
            is_playing: playing ?? Boolean(video && !video.paused),
            playback_rate: speed,
        };

        pendingOutboundStateRef.current = message;
        if (socketRef.current?.readyState === WebSocket.OPEN) {
            socketRef.current.send(JSON.stringify(message));
            pendingOutboundStateRef.current = null;
        }
    };

    useEffect(() => {
        if (!eventId || !synchronize) {
            return undefined;
        }

        let reconnectTimer;
        let closed = false;
        const socketUrl = new URL(API_URL);
        socketUrl.protocol = socketUrl.protocol === "https:" ? "wss:" : "ws:";
        socketUrl.pathname = `${socketUrl.pathname.replace(/\/$/, "")}/ws/events/${encodeURIComponent(eventId)}`;
        socketUrl.searchParams.set("token", localStorage.getItem("watch-party-token") || "");

        const connect = () => {
            if (closed) return;
            setConnectionStatus("Connecting");
            const socket = new WebSocket(socketUrl);
            socketRef.current = socket;

            socket.onopen = () => {
                setConnectionStatus("Connected");
                if (pendingOutboundStateRef.current) {
                    socket.send(JSON.stringify(pendingOutboundStateRef.current));
                    pendingOutboundStateRef.current = null;
                }
            };

            socket.onmessage = (eventMessage) => {
                try {
                    const state = JSON.parse(eventMessage.data);
                    if (state.type !== "playback") return;
                    pendingRemoteStateRef.current = state;
                    applyRemotePlaybackRef.current?.(state);
                } catch {
                    setVideoError("Received an invalid playback update.");
                }
            };

            socket.onclose = () => {
                if (socketRef.current === socket) socketRef.current = null;
                if (closed) return;
                setConnectionStatus("Reconnecting");
                reconnectTimer = window.setTimeout(connect, 1500);
            };

            socket.onerror = () => socket.close();
        };

        applyRemotePlaybackRef.current = (state) => {
            const video = videoRef.current;
            if (!video || video.readyState < 1) return;

            const elapsed = state.is_playing
                ? Math.max(0, Date.now() / 1000 - state.updated_at) * state.playback_rate
                : 0;
            const targetTime = Math.max(0, state.current_time + elapsed);
            const boundedTime = Number.isFinite(video.duration)
                ? Math.min(targetTime, video.duration)
                : targetTime;

            if (Math.abs(video.currentTime - boundedTime) > 0.75) {
                video.currentTime = boundedTime;
            }
            video.playbackRate = state.playback_rate;
            setPlaybackRate(String(state.playback_rate));
            setCurrentTime(boundedTime);
            setIsPlaying(state.is_playing);

            if (state.is_playing) {
                video.play().catch(() => {
                    setVideoError("Playback was blocked by the browser. Press Play to resume.");
                });
            } else {
                video.pause();
            }
        };

        connect();
        return () => {
            closed = true;
            window.clearTimeout(reconnectTimer);
            applyRemotePlaybackRef.current = null;
            socketRef.current?.close();
            socketRef.current = null;
        };
    }, [eventId, synchronize]);

    // Format video time
    const formatTime = (seconds) => {
        if (!Number.isFinite(seconds)) return "0:00";

        const min = Math.floor(seconds / 60);
        const sec = Math.floor(seconds % 60)
            .toString()
            .padStart(2, "0");

        return `${min}:${sec}`;
    };

    // Play / Pause
    const togglePlayback = () => {
        const video = videoRef.current;

        if (!video) return;

        if (video.paused) {
            video.play().catch(() => {
                setVideoError("Unable to play this video.");
            });
            sendPlaybackState(true);
        } else {
            video.pause();
            sendPlaybackState(false);
        }
    };

    // Video seek
    const seekVideo = (e) => {
        const time = Number(e.target.value);

        if (videoRef.current) {
            videoRef.current.currentTime = time;
            sendPlaybackState(!videoRef.current.paused, time);
        }

        setCurrentTime(time);
    };

    // Playback speed
    const changeSpeed = (e) => {
        const speed = e.target.value;

        setPlaybackRate(speed);

        if (videoRef.current) {
            videoRef.current.playbackRate = Number(speed);
            sendPlaybackState(
                !videoRef.current.paused,
                videoRef.current.currentTime,
                Number(speed)
            );
        }
    };

    // Mute / Unmute participant UI
    const toggleParticipantMute = (participantName) => {
        setMutedParticipants((previous) => ({
            ...previous,
            [participantName]: !previous[participantName],
        }));
    };

    // Record reaction
    const recordReaction = async (reaction) => {
        if (!event?.id || !videoUrl || savingReaction) return;

        setSavingReaction(true);

        try {
            await saveWatchReaction(
                event.id,
                reaction,
                currentTime,
                localStorage.getItem("watch-party-token")
            );

            setReactionStatus(
                `${reaction} detected at ${formatTime(currentTime)}`
            );
        } catch (error) {
            setReactionStatus(
                error.message || "Reaction could not be saved."
            );
        } finally {
            setSavingReaction(false);
        }
    };

    // Leave room
    const leaveRoom = () => {
        if (onBack) {
            onBack();
        }
    };

    return (
        <main className="watch-party-page">

            <section className="watch-party-container">

                {/* HEADER */}

                <header className="watch-party-header">

                    <button
                        className="watch-back"
                        onClick={onBack}
                        type="button"
                    >
                        ‹
                    </button>

                    <h1>{title}</h1>

                    <div className="watch-header-status">
                        <span className="live-dot"></span>
                        Room is live · {synchronize && eventId ? connectionStatus : "Offline"}
                    </div>

                    <button
                        className="watch-end-button"
                        onClick={leaveRoom}
                        type="button"
                    >
                        End Room
                    </button>

                </header>


                {/* MAIN LAYOUT */}

                <div className="watch-party-layout">

                    {/* LEFT SIDE - VIDEO */}

                    <section className="watch-video-section">

                        <div className="watch-video-frame">

                            <div className="video-top-label">
                                <span>🎬 Movie Player</span>

                                <span>
                                    {isPlaying ? "Playing" : "Paused"}
                                </span>
                            </div>

                            {videoUrl ? (

                                <video
                                    ref={videoRef}
                                    src={videoUrl}
                                    className="watch-video"
                                    playsInline
                                    preload="metadata"
                                    muted={isMuted}

                                    onLoadedMetadata={(e) => {
                                        const video = e.currentTarget;

                                        setDuration(video.duration);

                                        video.playbackRate =
                                            Number(playbackRate);

                                        if (event?.id) {
                                            saveEventDuration(
                                                event.id,
                                                video.duration,
                                                localStorage.getItem("watch-party-token")
                                            ).catch(() => {});
                                        }

                                        if (initialTime > 0) {
                                            video.currentTime = Math.min(
                                                initialTime,
                                                video.duration || initialTime
                                            );
                                        }

                                        if (pendingRemoteStateRef.current) {
                                            applyRemotePlaybackRef.current?.(
                                                pendingRemoteStateRef.current
                                            );
                                        }
                                    }}

                                    onTimeUpdate={(e) => {
                                        setCurrentTime(
                                            e.currentTarget.currentTime
                                        );
                                    }}

                                    onPlay={() => setIsPlaying(true)}
                                    onPause={() => setIsPlaying(false)}

                                    onError={() => {
                                        setVideoError(
                                            "Video could not be loaded."
                                        );
                                    }}
                                />

                            ) : (

                                <div className="watch-video-placeholder">
                                    <span>🎬</span>
                                    <p>No video available</p>
                                </div>

                            )}

                            {/* CENTER PLAY BUTTON */}

                            <button
                                type="button"
                                className={`center-play-button ${
                                    isPlaying ? "playing" : ""
                                }`}
                                onClick={togglePlayback}
                                disabled={!videoUrl}
                                aria-label={
                                    isPlaying ? "Pause video" : "Play video"
                                }
                            >
                                {isPlaying ? "Ⅱ" : "▶"}
                            </button>

                            {/* VIDEO PROGRESS */}

                            <div className="video-bottom-progress">

                                <span>{formatTime(currentTime)}</span>

                                <input
                                    type="range"
                                    min="0"
                                    max={duration || 0}
                                    step="0.1"
                                    value={Math.min(
                                        currentTime,
                                        duration || 0
                                    )}
                                    onChange={seekVideo}
                                    disabled={!videoUrl || !duration}
                                />

                                <span>{formatTime(duration)}</span>

                            </div>

                        </div>

                        {videoError && (
                            <p className="watch-video-error">
                                {videoError}
                            </p>
                        )}


                        {/* DETECTED REACTIONS */}

                        <div className="detected-reactions">
                            {reactionStatus}
                        </div>


                        {/* PLAYBACK CONTROLS */}

                        <div className="watch-playback-controls">

                            <button
                                type="button"
                                onClick={togglePlayback}
                                disabled={!videoUrl}
                            >
                                {isPlaying ? "Ⅱ Pause" : "▶ Play"}
                            </button>

                            <button
                                type="button"
                                onClick={() => setIsMuted(!isMuted)}
                                disabled={!videoUrl}
                            >
                                {isMuted ? "Unmute" : "Mute"}
                            </button>

                            <label>
                                Speed

                                <select
                                    value={playbackRate}
                                    onChange={changeSpeed}
                                    disabled={!videoUrl}
                                >
                                    <option value="0.5">0.5x</option>
                                    <option value="0.75">0.75x</option>
                                    <option value="1">1x</option>
                                    <option value="1.25">1.25x</option>
                                    <option value="1.5">1.5x</option>
                                    <option value="2">2x</option>
                                </select>
                            </label>

                        </div>


                        {/* REACTION BUTTONS */}

                        <div className="watch-reaction-buttons">

                            {[
                                "Laughing",
                                "Cheering",
                                "Surprise",
                                "Crying",
                            ].map((reaction) => (

                                <button
                                    key={reaction}
                                    type="button"
                                    disabled={
                                        !videoUrl ||
                                        !event?.id ||
                                        savingReaction
                                    }
                                    onClick={() => recordReaction(reaction)}
                                >
                                    {reaction}
                                </button>

                            ))}

                        </div>


                        {/* MIC CAMERA LEAVE */}

                        <div className="watch-bottom-actions">

                            <button
                                type="button"
                                className={
                                    micOn ? "action-active" : "action-off"
                                }
                                onClick={() => setMicOn(!micOn)}
                            >
                                <span>🎙</span>
                                {micOn ? "Mic On" : "Mic Off"}
                            </button>

                            <button
                                type="button"
                                className={
                                    cameraOn
                                        ? "action-active"
                                        : "action-off"
                                }
                                onClick={() => setCameraOn(!cameraOn)}
                            >
                                <span>📹</span>
                                {cameraOn ? "Camera On" : "Camera Off"}
                            </button>

                            <button
                                type="button"
                                className="leave-action"
                                onClick={leaveRoom}
                            >
                                <span>☎</span>
                                Leave
                            </button>

                        </div>

                    </section>


                    {/* RIGHT SIDE - PARTICIPANTS */}

                    <aside className="watch-participants">

                        <h2>Participants</h2>

                        <div className="watch-participants-list">

                            {participants.map((person, index) => {

                                const isParticipantMuted =
                                    Boolean(
                                        mutedParticipants[person.name]
                                    );

                                return (

                                    <div
                                        className="watch-participant-card"
                                        key={person.name}
                                    >

                                        {/* AVATAR */}

                                        <div className="watch-participant-avatar">
                                            {person.initial}
                                        </div>

                                        {/* PARTICIPANT INFO */}

                                        <div className="watch-participant-info">

                                            <strong>
                                                {person.name}
                                            </strong>

                                            <span>
                                                <i></i>
                                                {person.status}
                                            </span>

                                        </div>

                                        {/* HOST LABEL */}

                                        {index === 0 ? (

                                            <span className="host-label">
                                                Host
                                            </span>

                                        ) : (

                                            /* MUTE / UNMUTE BUTTON */

                                            <button
                                                type="button"
                                                className={`participant-mute-button ${
                                                    isParticipantMuted
                                                        ? "is-muted"
                                                        : ""
                                                }`}
                                                onClick={() =>
                                                    toggleParticipantMute(
                                                        person.name
                                                    )
                                                }
                                            >
                                                {isParticipantMuted
                                                    ? "Unmute"
                                                    : "Mute"}
                                            </button>

                                        )}

                                    </div>

                                );
                            })}

                        </div>

                    </aside>

                </div>

            </section>

        </main>
    );
}
