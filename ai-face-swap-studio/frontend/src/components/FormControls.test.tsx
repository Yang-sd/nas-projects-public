import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { Field, SelectInput, TextInput } from "./FormControls";

describe("form controls", () => {
  it("associates labels and keeps error text ahead of hints", async () => {
    render(
      <Field label="输出质量" htmlFor="quality" hint="1 - 100" error="超出范围">
        <TextInput id="quality" defaultValue="120" />
      </Field>,
    );

    const input = screen.getByRole("textbox", { name: "输出质量" });
    await userEvent.clear(input);
    await userEvent.type(input, "92");
    expect(input).toHaveValue("92");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("超出范围");
    expect(screen.getByText("超出范围")).toBeVisible();
    expect(screen.queryByText("1 - 100")).not.toBeInTheDocument();
  });

  it("exposes native select behavior", async () => {
    render(
      <Field label="格式" htmlFor="format">
        <SelectInput id="format" defaultValue="png">
          <option value="png">PNG</option>
          <option value="webp">WebP</option>
        </SelectInput>
      </Field>,
    );

    const select = screen.getByRole("combobox", { name: "格式" });
    await userEvent.selectOptions(select, "webp");
    expect(select).toHaveValue("webp");
  });
});
