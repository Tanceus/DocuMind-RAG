import { useCallback, useEffect, useRef, useState } from "react";
import { api, loadToken, saveToken } from "./api";

function formatBytes(size) {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(0)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function SourceList({ sources }) {
  if (!sources?.length) return null;
  return (
    <aside className="sources" aria-label="Retrieved sources">
      <p className="sources-label">Sources</p>
      <ul>
        {sources.map((source) => (
          <li key={`${source.document_id}-${source.chunk_index}`}>
            <p className="source-title">
              {source.filename}
              <span>chunk {source.chunk_index}</span>
            </p>
            <p className="source-score">{Math.round(source.score * 100)}% match</p>
            <p className="source-excerpt">{source.excerpt}</p>
          </li>
        ))}
      </ul>
    </aside>
  );
}

function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (mode === "register") {
        await api("/auth/register", { method: "POST", json: { email, password } });
      }
      const token = await api("/auth/login", { method: "POST", json: { email, password } });
      saveToken(token.access_token);
      const me = await api("/auth/me", { token: token.access_token });
      onAuthenticated(token.access_token, me);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-screen">
      <form className="auth-card" onSubmit={submit}>
        <p className="brand-mark">DocuMind</p>
        <h1>{mode === "login" ? "Sign in" : "Create an account"}</h1>
        <p className="lede">Ask questions against the documents you upload.</p>
        <label>
          Email
          <input
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            minLength={mode === "register" ? 8 : 1}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>
        {error ? (
          <p className="form-error" role="alert">
            {error}
          </p>
        ) : null}
        <button type="submit" disabled={busy}>
          {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
        </button>
        <button
          type="button"
          className="text-button"
          onClick={() => {
            setMode(mode === "login" ? "register" : "login");
            setError("");
          }}
        >
          {mode === "login" ? "Need an account? Register" : "Already registered? Sign in"}
        </button>
      </form>
    </main>
  );
}

export default function App() {
  const [token, setToken] = useState(loadToken);
  const [user, setUser] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [conversations, setConversations] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [asking, setAsking] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const threadRef = useRef(null);
  const fileRef = useRef(null);

  const refreshLists = useCallback(async (authToken) => {
    const [docs, chats] = await Promise.all([
      api("/documents", { token: authToken }),
      api("/conversations", { token: authToken }),
    ]);
    setDocuments(docs);
    setConversations(chats);
  }, []);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setLoadingDocs(true);
    api("/auth/me", { token })
      .then((me) => {
        if (cancelled) return;
        setUser(me);
        return refreshLists(token);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err.status === 401) {
          saveToken("");
          setToken("");
        } else setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setLoadingDocs(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token, refreshLists]);

  useEffect(() => {
    threadRef.current?.scrollTo({ top: threadRef.current.scrollHeight });
  }, [messages, asking]);

  async function openConversation(id) {
    setError("");
    setSidebarOpen(false);
    setActiveId(id);
    try {
      const conversation = await api(`/conversations/${id}`, { token });
      setMessages(conversation.messages || []);
    } catch (err) {
      setError(err.message);
    }
  }

  function startNewConversation() {
    setActiveId(null);
    setMessages([]);
    setQuestion("");
    setError("");
    setSidebarOpen(false);
  }

  async function uploadFile(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError("");
    setUploading(true);
    try {
      await api("/documents", { method: "POST", token, file });
      await refreshLists(token);
    } catch (err) {
      setError(err.message);
    } finally {
      setUploading(false);
    }
  }

  async function removeDocument(document) {
    const confirmed = window.confirm(`Delete ${document.filename}? Its chunks will be removed.`);
    if (!confirmed) return;
    setError("");
    try {
      await api(`/documents/${document.id}`, { method: "DELETE", token });
      await refreshLists(token);
    } catch (err) {
      setError(err.message);
    }
  }

  async function sendQuestion(event) {
    event.preventDefault();
    const text = question.trim();
    if (!text || asking) return;
    if (!documents.length) {
      setError("Upload a PDF or TXT document before asking a question.");
      return;
    }
    setError("");
    setAsking(true);
    setQuestion("");
    setMessages((current) => [...current, { id: `local-${Date.now()}`, role: "user", content: text }]);
    try {
      const result = await api("/chat", {
        method: "POST",
        token,
        json: { question: text, conversation_id: activeId },
      });
      setActiveId(result.conversation_id);
      const conversation = await api(`/conversations/${result.conversation_id}`, { token });
      setMessages(conversation.messages || []);
      await refreshLists(token);
    } catch (err) {
      setError(err.message);
    } finally {
      setAsking(false);
    }
  }

  function signOut() {
    saveToken("");
    setToken("");
    setUser(null);
    setDocuments([]);
    setConversations([]);
    setMessages([]);
    setActiveId(null);
  }

  if (!token) {
    return (
      <AuthScreen
        onAuthenticated={(nextToken, me) => {
          setToken(nextToken);
          setUser(me);
        }}
      />
    );
  }

  return (
    <div className="shell">
      <button
        type="button"
        className="menu-toggle"
        aria-expanded={sidebarOpen}
        onClick={() => setSidebarOpen((open) => !open)}
      >
        {sidebarOpen ? "Close menu" : "Documents"}
      </button>
      <aside className={sidebarOpen ? "sidebar open" : "sidebar"}>
        <div className="sidebar-head">
          <p className="brand-mark">DocuMind</p>
          <button type="button" onClick={startNewConversation}>
            New conversation
          </button>
        </div>

        <section aria-labelledby="docs-heading">
          <div className="section-row">
            <h2 id="docs-heading">Documents</h2>
            <button type="button" onClick={() => fileRef.current?.click()} disabled={uploading}>
              {uploading ? "Indexing…" : "Upload"}
            </button>
          </div>
          <input
            ref={fileRef}
            className="file-input"
            type="file"
            accept=".pdf,.txt,application/pdf,text/plain"
            aria-label="Upload a PDF or TXT document"
            onChange={uploadFile}
          />
          <p className="status-line" role="status">
            {uploading
              ? "Uploading and indexing the document."
              : loadingDocs
                ? "Loading documents."
                : documents.length
                  ? `${documents.length} ready`
                  : "No documents yet"}
          </p>
          {documents.length === 0 && !loadingDocs ? (
            <p className="empty-note">Upload a PDF or TXT file to start.</p>
          ) : (
            <ul className="doc-list">
              {documents.map((document) => (
                <li key={document.id}>
                  <div>
                    <p className="doc-name">{document.filename}</p>
                    <p className="doc-meta">
                      Ready · {document.chunk_count} {document.chunk_count === 1 ? "chunk" : "chunks"} · {formatBytes(document.byte_size)}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="danger"
                    aria-label={`Delete ${document.filename}`}
                    onClick={() => removeDocument(document)}
                  >
                    Delete
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section aria-labelledby="history-heading">
          <h2 id="history-heading">History</h2>
          {conversations.length === 0 ? (
            <p className="empty-note">No conversations yet.</p>
          ) : (
            <ul className="history-list">
              {conversations.map((conversation) => (
                <li key={conversation.id}>
                  <button
                    type="button"
                    className={conversation.id === activeId ? "history active" : "history"}
                    onClick={() => openConversation(conversation.id)}
                  >
                    {conversation.title}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <footer className="sidebar-foot">
          <p>{user?.email}</p>
          <button type="button" className="text-button" onClick={signOut}>
            Sign out
          </button>
        </footer>
      </aside>

      <main className="chat">
        <div className="thread" ref={threadRef} aria-live="polite">
          {messages.length === 0 ? (
            <div className="empty-chat">
              <h1>Ask your documents</h1>
              <p>Answers stay tied to retrieved chunks. If nothing matches well, DocuMind says so. Check the sources.</p>
            </div>
          ) : (
            messages.map((message) => (
              <article key={message.id} className={message.role === "user" ? "bubble user" : "bubble answer"}>
                <p className="role">{message.role === "user" ? "You" : "DocuMind"}</p>
                <p className="message-body">{message.content}</p>
                {message.role === "assistant" ? <SourceList sources={message.sources} /> : null}
              </article>
            ))
          )}
          {asking ? <p className="pending">Looking through your documents…</p> : null}
        </div>
        {error ? (
          <p className="banner" role="alert">
            {error}
          </p>
        ) : null}
        <form className="composer" onSubmit={sendQuestion}>
          <label className="sr-only" htmlFor="question">
            Question
          </label>
          <textarea
            id="question"
            rows={2}
            maxLength={2000}
            placeholder="Ask a question about your documents"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <button type="submit" disabled={asking || !question.trim()}>
            {asking ? "Sending…" : "Send"}
          </button>
        </form>
      </main>
    </div>
  );
}
