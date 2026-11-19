import { useEffect, useState, useRef } from "react";

import ReactMarkdown from "react-markdown";
import {
  Handshake,
  FileText,
  Paperclip,
  Search,
  ShieldCheck,
  Mail,
  CheckCircle2,
  XCircle,
  Send,
  Sparkles,
  LogOut,
  Trash2,
  Home,
} from "lucide-react";

const API_URL = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");
const call = async (
  path: string,
  token: string,
  options: RequestInit = {}
): Promise<any> => {
  if (!API_URL) {
    throw new Error(
      "VITE_API_URL is not configured. Set it in your frontend environment and rebuild."
    );
  }

  const headers = new Headers(options.headers);

  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    headers,
  });

  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    console.error("API request failed:", {
      path,
      status: response.status,
      response: data,
    });

    // Clear an existing session only when an authenticated request gets 401.
    // A failed login has no token and therefore stays on the login form.
    if (response.status === 401 && token) {
      localStorage.removeItem("pc_token");
      window.location.reload();
      throw new Error("Your session has expired. Please sign in again.");
    }

    const message =
      typeof data === "object" && data !== null
        ? data.detail || data.message
        : data;

    throw new Error(message || `Request failed with status ${response.status}`);
  }

  if (typeof data === "string") {
    throw new Error(
      "The backend returned a non-JSON response. Check the API URL and backend route."
    );
  }

  return data;
};

type Doc = { id: number; filename: string; category: string; status: string };
type ChatMessage = {
  role: "user" | "assistant";
  content: string;
  tools_used?: string[];
};
export default function App() {
  const [token, setToken] = useState(localStorage.getItem("pc_token") || ""),
    [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [prompt, setPrompt] = useState(""),
    [current, setCurrent] = useState<Doc[]>([]),
    [history, setHistory] = useState<Doc[]>([]),
    [pending, setPending] = useState<any[]>([]),
    [gmail, setGmail] = useState<any>({ connected: false });
  const [activePage, setActivePage] = useState<"home" | "gmail">("home");

  const [attachmentMenuOpen, setAttachmentMenuOpen] = useState(false);

  const currentFileRef = useRef<HTMLInputElement>(null);
  const historyFileRef = useRef<HTMLInputElement>(null);

  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    {
      role: "assistant",
      content:
        "Hello! I'm your Procurement Intelligence Copilot. I can help you analyse quotations, research suppliers, retrieve historical procurement information and prepare negotiation strategies. What would you like to work on?",
    },
  ]);

  const [chatInput, setChatInput] = useState("");
  const [chatBusy, setChatBusy] = useState(false);
  const [result, setResult] = useState<any>(null),
    [vendor, setVendor] = useState(""),
    [after, setAfter] = useState(""),
    [before, setBefore] = useState(""),
    [label, setLabel] = useState("");
  const [recipient, setRecipient] = useState(""),
    [subject, setSubject] = useState("Request for revised quotation"),
    [body, setBody] = useState(""),
    [draftId, setDraftId] = useState<number | null>(null),
    [draftStatus, setDraftStatus] = useState("");
  const [points, setPoints] = useState([
      "price reduction",
      "extended warranty",
      "free delivery",
      "installation",
    ]),
    [emailAttachments, setEmailAttachments] = useState<string[]>([]),
    [attachmentNames, setAttachmentNames] = useState<string[]>([]);

  async function load() {
    // Documents are core workspace data; surface an error if this request fails.
    const docs = await call("/api/documents", token);

    setCurrent(docs.filter((x: Doc) => x.category === "current_quote"));
    setHistory(
      docs.filter((x: Doc) => ["historical", "gmail"].includes(x.category))
    );

    // Gmail is optional. A Gmail-specific error should not block the workspace.
    try {
      setPending(await call("/api/gmail/pending", token));
    } catch (e) {
      console.error("Could not load Gmail pending items:", e);
      setPending([]);
    }

    try {
      setGmail(await call("/api/gmail/status", token));
    } catch (e) {
      console.error("Could not load Gmail connection status:", e);
      setGmail({ connected: false });
    }
  }

  useEffect(() => {
    if (token) load().catch((e) => setError(e.message));
  }, [token]);
  async function auth(register: boolean) {
    try {
      const d = await call(
        register ? "/api/auth/register" : "/api/auth/login",
        "",
        { method: "POST", body: JSON.stringify({ email, password }) }
      );
      localStorage.setItem("pc_token", d.access_token);
      setToken(d.access_token);
      setError("");
    } catch (e: any) {
      setError(e.message);
    }
  }
  async function upload(file: File, category: string) {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("category", category);
    await call("/api/documents/upload", token, { method: "POST", body: fd });
    await load();
  }

  async function sendChat() {
    const message = chatInput.trim();

    if (!message || chatBusy) return;

    setChatMessages((previous) => [
      ...previous,
      { role: "user", content: message },
    ]);

    setChatInput("");
    setChatBusy(true);
    setError("");

    try {
      const response = await call("/api/chat", token, {
        method: "POST",
        body: JSON.stringify({
          message,
          current_document_ids: current.map((doc) => doc.id),
        }),
      });

      setChatMessages((previous) => [
        ...previous,
        {
          role: "assistant",
          content: response.answer,
          tools_used: response.tools_used || [],
        },
      ]);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setChatBusy(false);
    }
  }

  async function prepare() {
    setBusy(true);
    setError("");
    setResult(null);

    try {
      const selectedCurrent = current.map((x: Doc) => x.id);

      const selectedHistory = history
        .filter((x: Doc) => x.status === "INGESTED")
        .map((x: Doc) => x.id);

      const payload = {
        prompt,
        current_document_ids: selectedCurrent,
        historical_document_ids: selectedHistory,
        selected_vendor: vendor || null,
      };

      console.log("Negotiation request:", payload);

      const d = await call("/api/strategy/prepare", token, {
        method: "POST",
        body: JSON.stringify(payload),
      });

      setResult(d);
      setVendor(d.comparison?.quotes?.[0]?.vendor_name || "");
    } catch (e: any) {
      setError(e.message);
      console.error("Negotiation analysis failed:", e);
    } finally {
      setBusy(false);
    }
  }

  async function connect() {
    try {
      const d = await call("/api/gmail/connect", token);
      window.location.href = d.authorization_url;
    } catch (e: any) {
      setError(e.message);
    }
  }
  async function searchGmail() {
    setBusy(true);
    try {
      await call("/api/gmail/search", token, {
        method: "POST",
        body: JSON.stringify({
          date_after: after || null,
          date_before: before || null,
          label: label || null,
          max_results: 50,
        }),
      });
      await load();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  async function reviewDoc(id: number, approve: boolean) {
    try {
      await call(
        `/api/documents/${id}/${approve ? "approve" : "reject"}`,
        token,
        { method: "POST" }
      );
      await load();
    } catch (e: any) {
      setError(e.message);
    }
  }
  async function uploadEmailAttachment(file: File) {
    const fd = new FormData();
    fd.append("file", file);
    const d = await call("/api/email/attachments", token, {
      method: "POST",
      body: fd,
    });
    setEmailAttachments((v) => [...v, d.path]);
    setAttachmentNames((v) => [...v, d.filename]);
  }

  async function resetIngestion() {
    const confirmed = window.confirm(
      "Are you sure you want to reset your ingestion data? " +
        "All your uploaded quotations, historical documents, Gmail ingestion records, " +
        "and RAG data will be deleted. This cannot be undone."
    );

    if (!confirmed) return;

    setBusy(true);
    setError("");

    try {
      const response = await call("/api/documents/reset", token, {
        method: "DELETE",
      });

      setCurrent([]);
      setHistory([]);
      setPending([]);
      setResult(null);
      setPrompt("");
      setVendor("");

      await load();

      alert(
        `Ingestion reset successful. ${response.deleted_documents} documents deleted.`
      );
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function createDraft() {
    if (!result?.analysis_id) return;
    try {
      const d = await call("/api/email/drafts", token, {
        method: "POST",
        body: JSON.stringify({
          analysis_id: result.analysis_id,
          recipient,
          subject,
          body:
            body ||
            `Thank you for your quotation. After reviewing the proposal and comparing commercial terms, we would like to discuss ${points.join(
              ", "
            )}. Please share your best revised offer and confirm the inclusions and delivery commitments.`,
          attachments: emailAttachments,
        }),
      });
      setDraftId(d.draft_id);
      setDraftStatus(d.status);
      setBody(d.body);
    } catch (e: any) {
      setError(e.message);
    }
  }
  async function approveSend() {
    if (!draftId) return;
    try {
      await call(`/api/email/drafts/${draftId}/approve`, token, {
        method: "POST",
      });
      const d = await call(`/api/email/drafts/${draftId}/send`, token, {
        method: "POST",
      });
      setDraftStatus(d.status);
    } catch (e: any) {
      setError(e.message);
    }
  }
  if (!token)
    return (
      <div className="auth">
        <div className="authbox">
          <div className="brand">
            <Handshake />
            <div>
              <b>Procurement Copilot</b>
              <small>Negotiation intelligence backed by evidence</small>
            </div>
          </div>
          <h1>Sign in to your workspace</h1>
          <input
            placeholder="Email address"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <input
            placeholder="Password (8+ characters)"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <div className="row">
            <button onClick={() => auth(false)}>Sign in</button>
            <button className="secondary" onClick={() => auth(true)}>
              Create account
            </button>
          </div>
          {error && <p className="error">{error}</p>}
        </div>
      </div>
    );
  return (
    <div className="app">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="logo">
            <Handshake size={22} />
          </div>
          <div>
            <b>Procurement Copilot</b>
            <small>Intelligent purchasing</small>
          </div>
        </div>

        <div className="sidebar-menu">
          <span className="sidebar-label">WORKSPACE</span>

          <button
            className={activePage === "home" ? "nav-item active" : "nav-item"}
            onClick={() => {
              setActivePage("home");
              document
                .getElementById("home")
                ?.scrollIntoView({ behavior: "smooth" });
            }}
          >
            <Home size={18} />
            Home
          </button>

          <span className="sidebar-label">CONNECTED APPS</span>

          <button
            className={activePage === "gmail" ? "nav-item active" : "nav-item"}
            onClick={() => {
              setActivePage("gmail");
              document
                .getElementById("gmail")
                ?.scrollIntoView({ behavior: "smooth" });
            }}
          >
            <Mail size={18} />
            Gmail
          </button>

          <button className="sidebar-connect" onClick={connect}>
            {gmail.connected ? "Reconnect account" : "Connect Gmail account"}
          </button>
        </div>

        <div className="sidebar-bottom">
          <span className={gmail.connected ? "connected" : "disconnected"}>
            {gmail.connected ? "Gmail connected" : "Gmail disconnected"}
          </span>

          <button onClick={resetIngestion} disabled={busy}>
            <Trash2 size={15} /> Reset ingestion
          </button>

          <button
            onClick={() => {
              localStorage.removeItem("pc_token");
              setToken("");
            }}
          >
            <LogOut size={16} /> Sign out
          </button>
        </div>
      </aside>
      <main id="home">
        <section className="hero">
          <div className="eyebrow">
            <Sparkles size={14} /> PROCUREMENT INTELLIGENCE
          </div>
          <h1>
            Make your next vendor negotiation
            <br />
            <em>evidence-led.</em>
          </h1>
          <p>
            Chat naturally with your AI assistant. Upload procurement documents
            whenever you need quotation comparisons, supplier research or
            evidence-based negotiation support.
          </p>
        </section>
        <section className="chat-section">
          <div className="chat-heading">
            <div>
              <div className="eyebrow">AI PROCUREMENT ASSISTANT</div>
              <h2>Chat with your copilot</h2>
              <p>
                Ask questions naturally. The agent decides when to search
                documents, compare quotations or research market information.
              </p>
            </div>

            <span className="agent-status">
              <span className="status-dot"></span>
              AI Agent
            </span>
          </div>

          <div className="chat-messages">
            {chatMessages.map((message, index) => (
              <div
                key={index}
                className={`chat-message ${
                  message.role === "user" ? "user-message" : "assistant-message"
                }`}
              >
                <div className="message-label">
                  {message.role === "user" ? "You" : "Procurement Copilot"}
                </div>

                <div className="message-content">
                  <ReactMarkdown>{message.content}</ReactMarkdown>
                </div>

                {message.tools_used && message.tools_used.length > 0 && (
                  <div className="tool-indicators">
                    <span>Tools used:</span>

                    {message.tools_used.map((tool, toolIndex) => (
                      <span className="tool-badge" key={toolIndex}>
                        {tool}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}

            {chatBusy && (
              <div className="chat-loading">
                <span className="status-dot"></span>
                Copilot is thinking and analysing...
              </div>
            )}
          </div>

          <div className="chat-input-area">
            <div className="attachment-wrapper">
              <button
                type="button"
                className="attachment-button"
                title="Attach procurement documents"
                onClick={() => setAttachmentMenuOpen((open) => !open)}
              >
                <Paperclip size={19} />
              </button>

              {attachmentMenuOpen && (
                <div className="attachment-menu">
                  <button
                    type="button"
                    onClick={() => {
                      setAttachmentMenuOpen(false);
                      currentFileRef.current?.click();
                    }}
                  >
                    <FileText size={17} />
                    <span>
                      <b>Current vendor quotations</b>
                      <small>Upload offers to compare</small>
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setAttachmentMenuOpen(false);
                      historyFileRef.current?.click();
                    }}
                  >
                    <Paperclip size={17} />
                    <span>
                      <b>Historical & reference documents</b>
                      <small>
                        Upload invoices, contracts and past quotations
                      </small>
                    </span>
                  </button>
                </div>
              )}
            </div>

            <input
              ref={currentFileRef}
              type="file"
              hidden
              multiple
              accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
              onChange={(e) => {
                Array.from(e.target.files || []).forEach((file) =>
                  upload(file, "current_quote").catch((err) =>
                    setError(err.message)
                  )
                );
                e.currentTarget.value = "";
              }}
            />

            <input
              ref={historyFileRef}
              type="file"
              hidden
              multiple
              accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
              onChange={(e) => {
                Array.from(e.target.files || []).forEach((file) =>
                  upload(file, "historical").catch((err) =>
                    setError(err.message)
                  )
                );
                e.currentTarget.value = "";
              }}
            />

            <textarea
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  sendChat();
                }
              }}
              placeholder="Ask your procurement copilot anything..."
              disabled={chatBusy}
            />

            <button
              className="chat-send-button"
              onClick={sendChat}
              disabled={chatBusy || !chatInput.trim()}
            >
              <Send size={17} />
              {chatBusy ? "Thinking..." : "Send"}
            </button>
          </div>

          <div className="chat-footnote">
            Press Enter to send · Shift + Enter for a new line
          </div>
        </section>
        {/* <section className="composer">
          <label className="uploadzone">
            <FileText />
            <b>Current vendor quotations</b>
            <span>Offers you want to compare and negotiate</span>
            <input
              type="file"
              multiple
              accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
              onChange={(e) => {
                Array.from(e.target.files || []).forEach((f) =>
                  upload(f, "current_quote").catch((x) => setError(x.message))
                );
                e.currentTarget.value = "";
              }}
            />
          </label>
          <label className="uploadzone">
            <Paperclip />
            <b>Historical & reference documents</b>
            <span>
              Past quotations, invoices, contracts and purchase orders
            </span>
            <input
              type="file"
              multiple
              accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
              onChange={(e) => {
                Array.from(e.target.files || []).forEach((f) =>
                  upload(f, "historical").catch((x) => setError(x.message))
                );
                e.currentTarget.value = "";
              }}
            />
          </label>
        </section> */}
        {(current.length > 0 || history.length > 0) && (
          <section className="filepills">
            <div>
              <b>Current quotations</b>
              {current.map((d) => (
                <span className="pill" key={d.id}>
                  {d.filename}
                </span>
              ))}
            </div>
            <div>
              <b>Historical documents</b>
              {history.map((d) => (
                <span className="pill" key={d.id}>
                  {d.filename} · {d.status}
                  {d.status === "PENDING_APPROVAL" && (
                    <>
                      <button
                        className="miniapprove"
                        onClick={() => reviewDoc(d.id, true)}
                      >
                        Approve
                      </button>
                      <button
                        className="minireject"
                        onClick={() => reviewDoc(d.id, false)}
                      >
                        Reject
                      </button>
                    </>
                  )}
                </span>
              ))}
            </div>
          </section>
        )}
        {error && (
          <div className="errorbox">
            {error}
            <button onClick={() => setError("")}>Dismiss</button>
          </div>
        )}
        {result && (
          <section className="results">
            <div className="sectionhead">
              <div>
                <div className="eyebrow">ANALYSIS #{result.analysis_id}</div>
                <h2>Your negotiation intelligence brief</h2>
              </div>
              <span className="tag">Evidence-led draft</span>
            </div>
            {result.comparison?.quotes?.length > 0 ? (
              <div className="comparison">
                <h3>Vendor quotation comparison</h3>
                <p className="muted">
                  Compare commercial terms. Missing values are not treated as
                  zero.
                </p>
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        {[
                          "Vendor",
                          "Unit price",
                          "Qty",
                          "UOM",
                          "Tax",
                          "Currency",
                          "Shipping",
                          "Warranty",
                          "Installation",
                          "Payment",
                          "Delivery",
                        ].map((x) => (
                          <th key={x}>{x}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {result.comparison.quotes.map((q: any, i: number) => (
                        <tr key={i}>
                          <td>{q.vendor_name}</td>
                          <td>{q.unit_price_value ?? "Not stated"}</td>
                          <td>{q.quantity ?? "—"}</td>
                          <td>{q.unit_of_measure ?? "—"}</td>
                          <td>{q.taxes ?? "—"}</td>
                          <td>{q.currency ?? "—"}</td>
                          <td>{q.shipping ?? "—"}</td>
                          <td>{q.warranty ?? "—"}</td>
                          <td>{q.installation ?? "—"}</td>
                          <td>{q.payment_terms ?? "—"}</td>
                          <td>{q.delivery_schedule ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {result.comparison.currency_warning && (
                  <p className="warning">
                    {result.comparison.currency_warning}
                  </p>
                )}
                <label className="selectvendor">
                  Select the vendor you want to negotiate with
                  <select
                    value={vendor}
                    onChange={(e) => setVendor(e.target.value)}
                  >
                    {result.comparison.quotes.map((q: any, i: number) => (
                      <option key={i} value={q.vendor_name}>
                        {q.vendor_name}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            ) : (
              <div className="comparison">
                <h3>Preliminary negotiation strategy</h3>
                <p className="muted">
                  No current vendor quotations were provided. This strategy is
                  based on the procurement request, approved historical
                  documents and market research where available. No vendor
                  comparison or current offer prices have been assumed.
                </p>
              </div>
            )}
            <article className="report">
              <ReactMarkdown>{result.strategy}</ReactMarkdown>
            </article>
            {result.market_sources?.length > 0 && (
              <div className="sources">
                <b>Market research sources</b>
                {result.market_sources.map((s: any, i: number) => (
                  <a key={i} href={s.url} target="_blank" rel="noreferrer">
                    {s.title || s.url}
                  </a>
                ))}
              </div>
            )}
            {result.comparison?.quotes?.length > 0 && (
              <div className="emailcard">
                <h3>
                  <Mail size={18} /> Prepare vendor email
                </h3>
                <p className="muted">
                  Choose negotiation points, then edit the recipient, subject
                  and message before approval.
                </p>
                <div className="checks">
                  {[
                    "price reduction",
                    "extended warranty",
                    "free delivery",
                    "installation",
                    "bonus units",
                    "payment terms",
                    "service credits",
                    "price protection",
                  ].map((p) => (
                    <label key={p}>
                      <input
                        type="checkbox"
                        checked={points.includes(p)}
                        onChange={(e) =>
                          setPoints(
                            e.target.checked
                              ? [...points, p]
                              : points.filter((x) => x !== p)
                          )
                        }
                      />
                      {p}
                    </label>
                  ))}
                </div>
                <div className="emailfields">
                  <input
                    placeholder="Vendor email address"
                    value={recipient}
                    onChange={(e) => setRecipient(e.target.value)}
                  />
                  <input
                    placeholder="Email subject"
                    value={subject}
                    onChange={(e) => setSubject(e.target.value)}
                  />
                  <textarea
                    placeholder="Edit your negotiation email"
                    value={body}
                    onChange={(e) => setBody(e.target.value)}
                  />
                  <label className="attachlabel">
                    Attach files
                    <input
                      type="file"
                      multiple
                      accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
                      onChange={(e) =>
                        Array.from(e.target.files || []).forEach((f) =>
                          uploadEmailAttachment(f).catch((x) =>
                            setError(x.message)
                          )
                        )
                      }
                    />
                  </label>
                  <small>{attachmentNames.join(" · ")}</small>
                  <button onClick={createDraft}>Save editable draft</button>
                </div>
                {draftId && (
                  <div className="approval">
                    <span>
                      Draft status: <b>{draftStatus}</b>
                    </span>
                    <button onClick={approveSend}>
                      <Send size={15} /> Approve and send
                    </button>
                  </div>
                )}
              </div>
            )}
          </section>
        )}
        <section id="gmail" className="integrations">
          <div className="sectionhead">
            <div>
              <div className="eyebrow">CONNECTED KNOWLEDGE</div>
              <h2>Gmail procurement inbox</h2>
              <p className="muted">
                Search procurement-related messages. Nothing enters RAG until
                approved.
              </p>
            </div>
            <button className="outline" onClick={connect}>
              {gmail.connected ? "Reconnect Gmail" : "Connect Gmail"}
            </button>
          </div>
          {gmail.connected && (
            <>
              <div className="gmailfilters">
                <label>
                  After
                  <input
                    type="date"
                    value={after}
                    onChange={(e) => setAfter(e.target.value)}
                  />
                </label>
                <label>
                  Before
                  <input
                    type="date"
                    value={before}
                    onChange={(e) => setBefore(e.target.value)}
                  />
                </label>
                <label>
                  Gmail label
                  <input
                    placeholder="e.g. Procurement"
                    value={label}
                    onChange={(e) => setLabel(e.target.value)}
                  />
                </label>
                <button onClick={searchGmail} disabled={busy}>
                  <Search size={15} /> Search procurement emails
                </button>
              </div>
              {pending.map((p: any) => (
                <div className="pending" key={p.id}>
                  <div>
                    <b>{p.email?.subject || p.filename}</b>
                    <p>
                      {p.email?.from} · {p.email?.date}
                    </p>
                    <small>{p.email?.body_text || p.email?.snippet}</small>
                    <small>
                      Attachments:{" "}
                      {(p.email?.attachments || [])
                        .map((a: any) => a.filename)
                        .join(", ") || "none"}
                    </small>
                  </div>
                  <div className="row">
                    <button
                      className="approve"
                      onClick={() => reviewDoc(p.id, true)}
                    >
                      <CheckCircle2 size={15} /> Approve ingestion
                    </button>
                    <button
                      className="reject"
                      onClick={() => reviewDoc(p.id, false)}
                    >
                      <XCircle size={15} /> Reject
                    </button>
                  </div>
                </div>
              ))}
            </>
          )}
        </section>
        <footer>
          <ShieldCheck size={16} /> Human approval is enforced by the backend
          for ingestion and sending. Review all supplier-facing content before
          dispatch.
        </footer>
      </main>
    </div>
  );
}
