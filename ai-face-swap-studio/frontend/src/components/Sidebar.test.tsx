import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import Sidebar from "./Sidebar";

function renderSidebar(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Sidebar open={false} onClose={vi.fn()} storageText="8.0 GB 可用" storageError={false} />
    </MemoryRouter>,
  );
}

describe("Sidebar", () => {
  it("keeps a detail route inside its owning navigation item", () => {
    renderSidebar("/my-creations/creation-1");

    expect(screen.getByRole("complementary", { name: "主导航" })).toBeVisible();
    expect(screen.getByRole("link", { name: "My Creations" })).toHaveClass("is-active");
    expect(screen.getByText("8.0 GB 可用")).toBeVisible();
  });

  it("highlights every settings section as Settings", () => {
    renderSidebar("/settings/appearance");

    expect(screen.getByRole("link", { name: "Settings" })).toHaveClass("is-active");
  });
});
