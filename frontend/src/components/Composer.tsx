import { useState } from "react";

type Props = {
  disabled: boolean;
  allowWeb: boolean;
  webEnabled: boolean;
  maxLength: number;
  onWebChange: (value: boolean) => void;
  onSend: (text: string) => Promise<boolean> | boolean | void;
};

export default function Composer({
  disabled,
  allowWeb,
  webEnabled,
  maxLength,
  onWebChange,
  onSend,
}: Props) {
  const [value, setValue] = useState("");
  const [pending, setPending] = useState(false);

  async function submit() {
    const text = value.trim();
    if (!text || disabled || pending || text.length > maxLength) return;
    setPending(true);
    setValue("");
    try {
      const accepted = await onSend(text);
      if (accepted === false) setValue(text);
    } catch {
      setValue(text);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="composer">
      <textarea
        rows={3}
        value={value}
        maxLength={maxLength}
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={(event) => {
          // Enter while a Chinese IME is choosing a candidate only commits the
          // text; it must not send the question.
          if (event.nativeEvent.isComposing || event.keyCode === 229) return;
          if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            void submit();
          }
        }}
        placeholder="问任何和日记有关的问题…"
        aria-label="回忆问题"
        disabled={disabled || pending}
      />
      <div className="composer-actions">
        <label
          className={`web-toggle ${webEnabled ? "" : "disabled"}`}
          title="允许 AI 在需要时查公开资料；这次是否用了，看回答下方的联网说明"
        >
          <input
            type="checkbox"
            checked={allowWeb && webEnabled}
            onChange={(event) => onWebChange(event.target.checked)}
            disabled={!webEnabled}
          />
          允许联网
        </label>
        <button
          className="primary-button"
          onClick={() => void submit()}
          disabled={disabled || pending || !value.trim()}
        >
          {disabled || pending ? "回答中…" : "发送"}
        </button>
      </div>
    </div>
  );
}
