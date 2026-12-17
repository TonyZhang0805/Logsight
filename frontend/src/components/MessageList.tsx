import type { ChatMessage, WebSearchRecord } from "../api";
import EvidenceChips from "./EvidenceChips";
import type { ChatEvidence } from "../api";

function webSearchLine(record: WebSearchRecord): string {
  const query = record.query ?? "";
  switch (record.status) {
    case "ok":
      return `已联网搜索「${query}」 · ${record.result_count} 条资料`;
    case "no_results":
      return `联网搜索「${query}」没有找到可用资料`;
    case "failed":
      return "联网搜索失败，这次只依据日记回答";
    case "blocked":
      return "一次联网查询含日记细节，被隐私检查拦下，没有发出";
    case "disabled":
      return "这次没有开启联网";
    case "unavailable":
      return "联网搜索暂不可用，这次只依据日记回答";
    case "invalid":
      return "一次联网查询无效，没有发出";
    default:
      return "联网状态未知";
  }
}

type Props = {
  messages: ChatMessage[];
  streaming: boolean;
  streamingText: string;
  statusText: string;
  drafting: boolean;
  draftNotice: string;
  error: string;
  onEvidence: (item: ChatEvidence) => void;
};

export default function MessageList({
  messages,
  streaming,
  streamingText,
  statusText,
  drafting,
  draftNotice,
  error,
  onEvidence,
}: Props) {
  return (
    <div className="message-list">
      {messages.length === 0 && !streaming && (
        <p className="empty">从上面的卡开始，或者直接问一个问题。</p>
      )}
      {messages.map((message) => (
        <article key={message.id} className={`message message-${message.role}`}>
          <div className="message-body">{message.content}</div>
          {message.role === "assistant" && (
            <>
              <EvidenceChips items={message.evidence} onOpen={onEvidence} />
              {message.web_searches !== null &&
                (message.web_searches.length === 0 ? (
                  <p className="web-trace web-unused">本次未联网</p>
                ) : (
                  <div className="web-trace-group">
                    {message.web_searches.map((record, index) => (
                      <p
                        key={`${record.status}-${record.query ?? "none"}-${index}`}
                        className={`web-trace web-${record.status}`}
                      >
                        {webSearchLine(record)}
                      </p>
                    ))}
                  </div>
                ))}
              {message.web_sources.length > 0 && (
                <div className="web-block">
                  <p className="evidence-label">网上资料</p>
                  {message.web_sources.map((source) => (
                    <a key={source.url} href={source.url} target="_blank" rel="noreferrer">
                      {source.title} · {source.domain}
                    </a>
                  ))}
                </div>
              )}
              {message.used_ranges.length > 0 && (
                <div className="range-row">
                  {message.used_ranges.map((range) => (
                    <span key={`${range.start}-${range.end}`} className="range-chip">
                      {range.label}
                    </span>
                  ))}
                </div>
              )}
            </>
          )}
        </article>
      ))}
      {draftNotice && <p className="draft-notice">{draftNotice}</p>}
      {streaming && (
        <article className="message message-assistant message-streaming">
          {drafting && streamingText && <p className="draft-badge">草稿 · 核对中</p>}
          <div className="message-body">
            {streamingText ? (
              <>
                {streamingText}
                {streaming && (
                  <span className="stream-cursor" aria-hidden="true">
                    ▍
                  </span>
                )}
              </>
            ) : (
              <span className="muted" role="status">
                {statusText || "我在翻日记…"}
              </span>
            )}
          </div>
        </article>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  );
}
