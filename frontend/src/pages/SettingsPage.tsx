import { useState } from "react";
import { api } from "../api";
import { useDraft } from "../state/DraftContext";
import { clearAllEntryDraftCaches } from "../hooks/useEntryDraft";

export default function SettingsPage() {
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { clearDraft, settleAutosave, resumeAutosave } = useDraft();

  async function deleteAll() {
    if (busy) return;
    const typed = window.prompt("这会删除全部日记、会话和最近卡。输入 DELETE 确认：");
    if (typed !== "DELETE") return;
    setBusy(true);
    try {
      await settleAutosave();
      await api.deleteAll();
      clearDraft();
      clearAllEntryDraftCaches();
      setMessage("全部本地数据已删除。");
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败");
    } finally {
      resumeAutosave();
      setBusy(false);
    }
  }

  return (
    <div className="page narrow">
      <p className="eyebrow">设置 · local only</p>
      <h1>数据只在这台机器上。</h1>
      <p className="lede">
        Logsight 是单人本地应用。语料与数据库不进版本库；没有公开 demo，也不接外部分析。
      </p>

      <section className="card">
        <h2>导出</h2>
        <p className="muted">导出包含日记、回忆会话和最近卡；文件会下载到本机。</p>
        <div className="button-row">
          <a className="primary-button" href="/api/export?format=json" download>
            导出 JSON
          </a>
          <a className="secondary-button" href="/api/export?format=md" download>
            导出 Markdown
          </a>
        </div>
      </section>

      <section className="card danger-zone">
        <h2>删除全部数据</h2>
        <p className="muted">不可撤销。先导出备份。</p>
        <button className="danger-button" onClick={deleteAll} disabled={busy}>
          删除全部
        </button>
        {message && <p className="muted">{message}</p>}
        {error && <p className="error">{error}</p>}
      </section>

      <section className="card">
        <h2>隐私</h2>
        <p className="muted">Logsight 不是心理治疗或危机干预服务；需要时请找现实中的专业帮助。</p>
        <ul className="plain-list">
          <li>真实日记与故事线原稿不进仓库。</li>
          <li>API key 只在服务端 `.env.local`；浏览器端不出现。</li>
          <li>模型调用会明确使用 DeepSeek；联网搜索使用智谱；key 只在服务端。</li>
          <li>不做诊断、不编造；没有证据的回答会温柔说明，而不是补猜。</li>
        </ul>
      </section>
    </div>
  );
}
