import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ErrorState, LoadingState } from "./Feedback";

describe("feedback states", () => {
  it("announces an error and retries", async () => {
    const onRetry = vi.fn();
    render(<ErrorState message="服务离线" onRetry={onRetry} />);

    expect(screen.getByRole("alert")).toHaveTextContent("服务离线");
    await userEvent.click(screen.getByRole("button", { name: "重试" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("exposes a busy loading state with the requested row count", () => {
    const { container } = render(<LoadingState rows={4} />);

    expect(screen.getByLabelText("加载中")).toHaveAttribute("aria-busy", "true");
    expect(container.querySelectorAll(".loading-row")).toHaveLength(4);
  });
});
