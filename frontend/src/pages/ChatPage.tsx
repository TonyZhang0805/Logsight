import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  api,
  streamChat,
  type ChatEvidence,
  type ChatMessage,
  type Conversation,
  type RecentCard,
} from "../api";
import RecentCardView from "../components/RecentCard";
import MessageList from "../components/MessageList";
import Composer from "../components/Composer";
import EntryDrawer from "../components/EntryDrawer";
import { useChatAutoScroll } from "../hooks/useChatAutoScroll";
import { useRecentCard } from "../hooks/useRecentCard";

function tempUserMessage(content: string): ChatMessage {
  return {
    id: `temp-${Date.now()}`,
    role: "user",
    content,
    status: "complete",
    evidence: [],
    used_ranges: [],
    web_sources: [],
    web_searches: null,
    created_at: new Date().toISOString(),
  };
}

export default function ChatPage() {
  const { id } = useParams<{ id: string }>();
  const idRef = useRef(id);
  idRef.current = id;
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [card, setCard] = useState<RecentCard | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [statusText, setStatusText] = useState("");
  const [drafting, setDrafting] = useState(false);
  const [draftNotice, setDraftNotice] = useState("");
  const [allowWeb, setAllowWeb] = useState(false);
  const [webEnabled, setWebEnabled] = useState(false);
  const [cardExpanded, setCardExpanded] = useState(true);
  const [evidenceTarget, setEvidenceTarget] = useState<{ entryId: string; quote: string } | null>(
    null,
  );
  const [maxMessageChars, setMaxMessageChars] = useState(4000);
  const abortRef = useRef<AbortController | null>(null);
  const loadSeqRef = useRef(0);
  const sendSeqRef = useRef(0);
  const { card: liveCard } = useRecentCard();
  const followChat = useChatAutoScroll(id, loading, [
    messages,
    streaming,
    streamingText,
    statusText,
    draftNotice,
    error,
  ]);

  const load = useCallback(async () => {
    if (!id) return;
    const seq = ++loadSeqRef.current;
    try {
      const detail = await api.getConversation(id);
      if (seq !== loadSeqRef.current) return;
      setConversation(detail.conversation);
      setMessages(detail.messages);
      setCard(detail.recent_card);
      setLoading(false);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setError(err instanceof Error ? err.message : "会话加载失败");
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    setConversation(null);
    setMessages([]);
    setCard(null);
    setError("");
    setLoading(true);
    setCardExpanded(true);
    setEvidenceTarget(null);
    void load();
    return () => {
      loadSeqRef.current += 1;
      sendSeqRef.current += 1;
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, [id, load]);

  useEffect(() => {
    api
      .meta()
      .then((meta) => {
        setWebEnabled(meta.web_search_enabled);
        setAllowWeb(meta.web_search_enabled);
        setMaxMessageChars(meta.limits.max_message_chars);
      })
      .catch(() => setWebEnabled(false));
  }, []);

  useEffect(() => {
    if (messages.length > 0) setCardExpanded(false);
  }, [messages.length]);

  const currentCard = useMemo(() => {
    if (liveCard && (!card || liveCard.id !== card.id)) return liveCard;
    return card;
  }, [card, liveCard]);
  const cardUpdated = Boolean(liveCard && card && liveCard.id !== card.id);

  async function send(text: string, sourceCardId?: string): Promise<boolean> {
    if (!id || streaming) return false;
    followChat();
    const sendSeq = ++sendSeqRef.current;
    setError("");
    setStreaming(true);
    setStreamingText("");
    setStatusText("我在看该翻哪段日记…");
    setDrafting(false);
    setDraftNotice("");
    setMessages((current) => [...current, tempUserMessage(text)]);
    const controller = new AbortController();
    abortRef.current = controller;
    let accepted = false;
    let failed = false;
    let aborted = false;
    try {
      await streamChat(id, text, allowWeb, (event) => {
        if (event.event === "status") {
          setStatusText(String(event.data.detail ?? "我在翻日记…"));
        } else if (event.event === "draft") {
          setDrafting(true);
          setDraftNotice("");
        } else if (event.event === "token") {
          setStreamingText((current) => current + String(event.data.text ?? ""));
        } else if (event.event === "replace") {
          setStreamingText(String(event.data.text ?? ""));
          setDrafting(false);
          setDraftNotice("");
        } else if (event.event === "retract") {
          setStreamingText("");
          setDrafting(false);
          setDraftNotice(String(event.data.message ?? "刚才那句没通过核对，我收回。"));
        } else if (event.event === "error") {
          failed = true;
          setError(String(event.data.message ?? "回答失败，请重试"));
        }
      }, {
        sourceCardId,
        signal: controller.signal,
        onAccepted: () => {
          accepted = true;
        },
      });
    } catch (err) {
      if (controller.signal.aborted) {
        aborted = true;
      } else {
        failed = true;
        setError(err instanceof Error ? err.message : "回答失败，请重试");
      }
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
      setStreaming(false);
      setStreamingText("");
      setStatusText("");
      setDrafting(false);
      setDraftNotice("");
      if (!aborted) {
        await load();
        if (failed && sendSeq === sendSeqRef.current && idRef.current === id) {
          setError((current) => current || "回答失败，请重试");
        }
      }
    }
    return aborted || accepted;
  }

  if (loading) {
    return (
      <div className="page">
        <p className="muted">加载中…</p>
      </div>
    );
  }

  if (!conversation) {
    return (
      <div className="page">
        <p className="error">{error || "会话不存在"}</p>
        <Link to="/recall">← 回到回忆</Link>
      </div>
    );
  }

  return (
    <div className="page chat-page">
      <div className="chat-head">
        <Link className="back-link" to="/recall">
          ← 回忆
        </Link>
        <p className="eyebrow">{conversation.title}</p>
      </div>

      {currentCard && (
        <div className="chat-card-wrap">
          {cardUpdated && messages.length > 0 && (
            <p className="recent-card-updated">最近卡已更新</p>
          )}
          <RecentCardView
            card={currentCard}
            variant="conversation"
            expanded={cardExpanded}
            updated={cardUpdated && messages.length === 0}
            onSuggestion={(text) => send(text, currentCard.id)}
            onToggle={() => setCardExpanded((value) => !value)}
          />
        </div>
      )}

      <MessageList
        messages={messages}
        streaming={streaming}
        streamingText={streamingText}
        statusText={statusText}
        drafting={drafting}
        draftNotice={draftNotice}
        error={error}
        onEvidence={(item: ChatEvidence) =>
          setEvidenceTarget({ entryId: item.entry_id, quote: item.quote })
        }
      />

      <Composer
        disabled={streaming}
        allowWeb={allowWeb}
        webEnabled={webEnabled}
        onWebChange={setAllowWeb}
        onSend={send}
        maxLength={maxMessageChars}
      />

      <EntryDrawer
        entryId={evidenceTarget?.entryId ?? null}
        quote={evidenceTarget?.quote ?? ""}
        onClose={() => setEvidenceTarget(null)}
      />
    </div>
  );
}
