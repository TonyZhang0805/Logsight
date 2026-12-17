import type { DraftSaveStatus } from "../state/DraftContext";

type Props = {
  status: DraftSaveStatus;
  savedAt: string | null;
  empty?: boolean;
  mode?: "new" | "edit";
  className?: string;
};

function timeLabel(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export default function DraftStatus({
  status,
  savedAt,
  empty = false,
  mode = "new",
  className = "",
}: Props) {
  const editing = mode === "edit";
  let text = "";
  let tone = "";
  if (status === "loading") {
    text = editing ? "正在恢复修改…" : "正在恢复草稿…";
  } else if (status === "dirty") {
    text = editing ? "修改待自动保存…" : "草稿待自动保存…";
  } else if (status === "saving") {
    text = editing ? "正在保存修改…" : "正在保存草稿…";
  } else if (status === "error") {
    text = editing
      ? "修改已留在本机，连接恢复后自动同步"
      : "草稿已留在本机，连接恢复后自动同步";
    tone = " draft-status-error";
  } else if (empty) {
    text = editing ? "修改会自动保留" : "草稿会自动保留";
  } else {
    const time = timeLabel(savedAt);
    const saved = editing ? "未保存的修改已自动保留" : "草稿已自动保存";
    text = `${saved}${time ? ` · ${time}` : ""}`;
    tone = " draft-status-ok";
  }

  return (
    <span className={`draft-status${tone}${className ? ` ${className}` : ""}`} role="status">
      {text}
    </span>
  );
}
