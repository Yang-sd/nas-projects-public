import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ToastProvider, useToast } from "./ToastProvider";

function ToastHarness() {
  const { showToast } = useToast();
  return <button onClick={() => showToast("处理完成", "success")}>显示提示</button>;
}

describe("ToastProvider", () => {
  it("announces and closes a toast", async () => {
    render(<ToastProvider><ToastHarness /></ToastProvider>);

    await userEvent.click(screen.getByRole("button", { name: "显示提示" }));
    expect(screen.getByRole("status")).toHaveTextContent("处理完成");
    await userEvent.click(screen.getByRole("button", { name: "关闭提示" }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
