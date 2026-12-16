import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CircleHelp } from "lucide-react";
import { describe, expect, it, vi } from "vitest";

import { Button, IconButton, buttonClassName } from "./Button";

describe("Button", () => {
  it("disables interaction and exposes busy state while loading", async () => {
    const onClick = vi.fn();
    render(<Button loading onClick={onClick}>处理</Button>);

    const button = screen.getByRole("button", { name: "处理" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    await userEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("gives icon buttons an accessible name and pressed state", () => {
    render(<IconButton label="帮助" active><CircleHelp /></IconButton>);

    const button = screen.getByRole("button", { name: "帮助" });
    expect(button).toHaveAttribute("title", "帮助");
    expect(button).toHaveAttribute("aria-pressed", "true");
  });

  it("builds stable command classes", () => {
    expect(buttonClassName("primary", "compact", "custom")).toBe(
      "button button-primary compact custom",
    );
  });
});
