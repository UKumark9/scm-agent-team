export default function Sidebar({ user, chats, openId, onOpen, onDelete, onDialog, onSignOut }) {
  return (
    <aside aria-label="Chats">
      <p className="brand"><img src="/icon.svg" alt="" /> Supply chain team</p>
      <button className="primary" onClick={() => onOpen(null)}>New chat</button>
      <nav id="chats">
        {chats.map((chat) => (
          <div key={chat.id} className={chat.id === openId ? "chat open" : "chat"}>
            <button className="name" title={chat.title} onClick={() => onOpen(chat.id)}
              aria-current={chat.id === openId ? "page" : undefined}>
              {chat.title}
            </button>
            <button className="remove" title="Delete chat" aria-label={`Delete chat: ${chat.title}`}
              onClick={() => onDelete(chat)}>×</button>
          </div>
        ))}
      </nav>
      <div className="side-links">
        <button onClick={() => onDialog("memory")}>What it knows about you</button>
        <button onClick={() => onDialog("escalations")}>Approved escalations</button>
      </div>
      <div className="account">
        <div>
          <b>{user.name}</b>
          <span title={user.email}>{user.email}</span>
        </div>
        <button onClick={onSignOut}>Sign out</button>
      </div>
    </aside>
  );
}
