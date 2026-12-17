import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import Composer from "./Composer";

afterEach(cleanup);

function renderComposer(onSend: (text: string) => Promise<boolean>) {
  return render(
    <Composer
      disabled={false}
      allowWeb={false}
      webEnabled={false}
      maxLength={4000}
      onWebChange={() => {}}
      onSend={onSend}
    />,
  );
}

it("restores the question when the send request is rejected", async () => {
  const onSend = vi.fn(async () => false);
  renderComposer(onSend);

  const textarea = screen.getByLabelText("回忆问题");
  fireEvent.change(textarea, { target: { value: "这句话还想再问一次" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));

  await waitFor(() => expect(textarea).toHaveValue("这句话还想再问一次"));
  expect(onSend).toHaveBeenCalledWith("这句话还想再问一次");
});

it("clears the question after an accepted send", async () => {
  const onSend = vi.fn(async () => true);
  renderComposer(onSend);

  const textarea = screen.getByLabelText("回忆问题");
  fireEvent.change(textarea, { target: { value: "这个问题已经发送" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));

  await waitFor(() => expect(textarea).toHaveValue(""));
});

it("does not send an Enter that is only confirming a Chinese IME candidate", async () => {
  const onSend = vi.fn(async () => true);
  renderComposer(onSend);

  const textarea = screen.getByLabelText("回忆问题");
  fireEvent.compositionStart(textarea);
  fireEvent.change(textarea, { target: { value: "你的" } });
  fireEvent.keyDown(textarea, { key: "Enter", isComposing: true, keyCode: 229 });

  expect(onSend).not.toHaveBeenCalled();
  expect(textarea).toHaveValue("你的");

  fireEvent.keyDown(textarea, { key: "Enter" });

  await waitFor(() => expect(onSend).toHaveBeenCalledWith("你的"));
});
