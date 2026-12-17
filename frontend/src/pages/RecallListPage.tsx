import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type Conversation } from "../api";
import RecentCardView from "../components/RecentCard";
import { useRecentCard } from "../hooks/useRecentCard";

export default function RecallListPage() {
  const navigate = useNavigate();
  const { card, status, loading: cardLoading, error: cardError } = useRecentCard();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await api.listConversations();
      setConversations(data.items);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function startConversation() {
    setBusy(true);
    setError("");
    try {
      const data = await api.createConversation();
      navigate(`/recall/${data.conversation.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "新建会话失败");
    } finally {
      setBusy(false);
    }
  }

  async function removeConversation(conversation: Conversation) {
    if (!window.confirm(`删除「${conversation.title}」？消息不可恢复。`)) return;
    try {
      await api.deleteConversation(conversation.id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败");
    }
  }

  return (
    <div className="page recall-page">
      <section className="hero recall-hero">
        <div>
          <p className="eyebrow">回忆 · recall</p>
          <h1>想从哪里说起？</h1>
          <p className="lede">日记是唯一的记忆。每次会话独立，你可以随时重新开始。</p>
        </div>
        <button className="primary-button" onClick={startConversation} disabled={busy}>
          {busy ? "新建中…" : "新建会话"}
        </button>
      </section>

      {error && <p className="error">{error}</p>}

      {cardError && <p className="error">最近卡加载失败：{cardError}</p>}
      {cardLoading ? (
        <p className="muted">正在看最近发生了什么…</p>
      ) : card ? (
        <RecentCardView
          card={card}
          variant="preview"
          onStart={startConversation}
        />
      ) : status === "generating" ? (
        <section className="empty-card">
          <p>最近卡更新中，稍等一会儿再看。</p>
        </section>
      ) : status === "failed" && !cardError ? (
        <section className="empty-card">
          <p>最近卡这次没生成出来，晚点再打开看看。</p>
        </section>
      ) : cardError ? null : (
        <section className="empty-card">
          <p>先写一篇日记，我就在这里等你。</p>
        </section>
      )}
      {status === "generating" && card && <p className="muted">最近卡更新中…</p>}

      <section className="list-head">
        <h2>会话</h2>
        <span className="muted">{conversations.length} 个</span>
      </section>

      {loading ? (
        <p className="muted">加载中…</p>
      ) : conversations.length === 0 ? (
        <p className="empty">还没有会话。从上面的卡开始，或者直接新建一个。</p>
      ) : (
        <ul className="conversation-list">
          {conversations.map((conversation) => (
            <li key={conversation.id} className="conversation-item">
              <button
                className="conversation-open"
                onClick={() => navigate(`/recall/${conversation.id}`)}
              >
                <span className="conversation-title">{conversation.title}</span>
                <span className="conversation-meta">
                  {conversation.message_count} 条 ·{" "}
                  {new Date(conversation.updated_at).toLocaleString("zh-CN", {
                    month: "numeric",
                    day: "numeric",
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </span>
              </button>
              <button
                className="text-button danger-text"
                onClick={() => removeConversation(conversation)}
                aria-label={`删除 ${conversation.title}`}
              >
                删除
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
