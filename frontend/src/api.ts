export type Entry = {
  id: string;
  entry_date: string;
  content: string;
  content_hash: string;
  created_at: string;
  updated_at: string;
};

export type EntryPage = {
  items: Entry[];
  total: number;
  page: number;
  page_size: number;
};

export type Draft = {
  entry_date: string;
  content: string;
  updated_at: string;
};

export type EntryDraft = {
  content: string;
  updated_at: string;
};

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export type Evidence = {
  entry_id: string;
  entry_date: string;
  quote: string;
  note?: string | null;
};

export type TimeRange = {
  start: string;
  end: string;
  label: string;
  role: "primary" | "comparison" | "context";
};

export type ChatEvidence = Evidence & {
  entry_exists: boolean;
  entry_changed: boolean;
};

export type WebSource = {
  title: string;
  url: string;
  snippet: string;
  domain: string;
  published_date?: string | null;
};

export type WebSearchStatus =
  | "ok"
  | "no_results"
  | "failed"
  | "blocked"
  | "disabled"
  | "unavailable"
  | "invalid";

export type WebSearchRecord = {
  query: string | null;
  status: WebSearchStatus;
  result_count: number;
};

export type RecentCard = {
  id: string;
  diary_revision: number;
  observation: string;
  suggestions: string[];
  evidence: ChatEvidence[];
  range: TimeRange;
  status: string;
  created_at: string;
};

export type Conversation = {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: string;
  answer_type?: string | null;
  evidence: ChatEvidence[];
  used_ranges: TimeRange[];
  web_sources: WebSource[];
  web_searches: WebSearchRecord[] | null;
  created_at: string;
};

export type ConversationDetail = {
  conversation: Conversation;
  messages: ChatMessage[];
  recent_card: RecentCard | null;
};

export type RecentCardResponse = {
  card: RecentCard | null;
  status: "ready" | "generating" | "failed";
  diary_revision: number;
};

export type AppMeta = {
  mode: string;
  model: string;
  web_search_enabled: boolean;
  diary: { first_date: string | null; last_date: string | null; count: number };
  limits: { max_message_chars: number; max_tool_calls: number };
};

export type ChatEvent = {
  event:
    | "status"
    | "ranges"
    | "draft"
    | "token"
    | "replace"
    | "retract"
    | "evidence"
    | "web_sources"
    | "done"
    | "error";
  data: Record<string, unknown>;
};


function responseErrorDetail(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return null;
  const messages = detail
    .map((item) => {
      if (!item || typeof item !== "object" || !("msg" in item)) return null;
      return typeof item.msg === "string" ? item.msg : null;
    })
    .filter((item): item is string => Boolean(item));
  return messages.length ? messages.join("；") : null;
}

async function responseError(response: Response): Promise<ApiError> {
  let detail = `请求失败（${response.status}）`;
  try {
    const body = await response.json();
    detail = responseErrorDetail(body?.detail) ?? detail;
  } catch {
    // keep default
  }
  return new ApiError(detail, response.status);
}


async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!response.ok) throw await responseError(response);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export type StreamChatOptions = {
  sourceCardId?: string;
  signal?: AbortSignal;
  onAccepted?: () => void;
};

export async function streamChat(
  conversationId: string,
  content: string,
  allowWeb: boolean,
  onEvent: (event: ChatEvent) => void,
  options: StreamChatOptions = {},
): Promise<void> {
  const response = await fetch(`/api/conversations/${conversationId}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    signal: options.signal,
    body: JSON.stringify({
      content,
      allow_web: allowWeb,
      ...(options.sourceCardId ? { source_card_id: options.sourceCardId } : {}),
    }),
  });
  if (!response.ok) throw await responseError(response);
  options.onAccepted?.();
  if (!response.body) throw new Error("浏览器不支持流式响应");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      let eventName = "message";
      const dataLines: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) eventName = line.slice(6).trim();
        if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
      }
      if (!dataLines.length) continue;
      try {
        onEvent({ event: eventName as ChatEvent["event"], data: JSON.parse(dataLines.join("\n")) });
      } catch {
        onEvent({ event: "error", data: { message: "回答格式异常，请重试" } });
      }
    }
  }
}


export const api = {
  listEntries: (q?: string) =>
    request<Entry[]>(`/api/entries${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  listEntriesPage: (q: string, page: number, pageSize = 10) => {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    if (q) params.set("q", q);
    return request<EntryPage>(`/api/entries/page?${params.toString()}`);
  },
  createEntry: (entry_date: string, content: string) =>
    request<Entry>("/api/entries", {
      method: "POST",
      body: JSON.stringify({ entry_date, content }),
    }),
  availableEntryDate: () =>
    request<{ date: string }>("/api/entries/available-date", { cache: "no-store" }),
  entryOnDate: async (date: string) => {
    const items = await request<Entry[]>(
      `/api/entries?from=${encodeURIComponent(date)}&to=${encodeURIComponent(date)}&limit=1`,
    );
    return items[0] ?? null;
  },
  updateEntry: (id: string, content: string) =>
    request<Entry>(`/api/entries/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ content }),
    }),
  deleteEntry: (id: string) =>
    request<void>(`/api/entries/${id}`, { method: "DELETE" }),
  getEntryDraft: (id: string) =>
    request<EntryDraft | null>(`/api/entries/${id}/draft`),
  saveEntryDraft: (id: string, content: string, baseContentHash?: string) =>
    request<EntryDraft | null>(`/api/entries/${id}/draft`, {
      method: "PUT",
      body: JSON.stringify({ content, base_content_hash: baseContentHash }),
    }),
  deleteEntryDraft: (id: string) =>
    request<void>(`/api/entries/${id}/draft`, { method: "DELETE" }),
  getDraft: () => request<Draft | null>("/api/draft"),
  saveDraft: (entry_date: string, content: string) =>
    request<Draft>("/api/draft", {
      method: "PUT",
      body: JSON.stringify({ entry_date, content }),
    }),
  deleteDraft: () => request<void>("/api/draft", { method: "DELETE" }),
  meta: () => request<AppMeta>("/api/meta"),
  listConversations: () => request<{ items: Conversation[] }>("/api/conversations"),
  createConversation: () =>
    request<{ conversation: Conversation; recent_card: RecentCard | null }>("/api/conversations", {
      method: "POST",
    }),
  getConversation: (id: string) => request<ConversationDetail>(`/api/conversations/${id}`),
  deleteConversation: (id: string) =>
    request<void>(`/api/conversations/${id}`, { method: "DELETE" }),
  getRecentCard: () => request<RecentCardResponse>("/api/recent-card"),
  getEntry: (id: string) => request<Entry>(`/api/entries/${id}`),
  deleteAll: () => request<void>("/api/data", { method: "DELETE" }),
};
