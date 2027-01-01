import { useEffect, useState } from "react";
import { api, SIGNED_OUT } from "./api.js";
import AuthPage from "./AuthPage.jsx";
import ChatPage from "./ChatPage.jsx";

export default function App() {
  const [user, setUser] = useState(undefined); // undefined: not known yet
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    api("session").then(({ user }) => setUser(user), (failure) => setError(failure.message));
    const signedOut = () => {
      setNotice("Your session has ended. Sign in to continue.");
      setUser(null);
    };
    window.addEventListener(SIGNED_OUT, signedOut);
    return () => window.removeEventListener(SIGNED_OUT, signedOut);
  }, []);

  async function signOut() {
    await api("session", "DELETE");
    window.history.replaceState(null, "", window.location.pathname); // forget the open chat
    setNotice("");
    setUser(null);
  }

  if (error)
    return (
      <div className="splash" role="alert">
        <p>{error}</p>
        <button onClick={() => window.location.reload()}>Try again</button>
      </div>
    );
  if (user === undefined) return <div className="splash">Loading</div>;
  if (user === null) return <AuthPage notice={notice} onSignedIn={setUser} />;
  // The key gives each user a fresh page, with nothing left over from the last one.
  return <ChatPage key={user.id} user={user} onSignOut={signOut} />;
}
