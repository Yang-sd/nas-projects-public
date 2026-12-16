export const routes = [
  { path: "/", label: "Overview" },
  { path: "/jobs", label: "Jobs" },
  { path: "/models", label: "Models" },
  { path: "/workers", label: "Workers" },
  { path: "/artifacts", label: "Artifacts" },
  { path: "/settings", label: "Settings" },
] as const;

export type ConsoleRoute = (typeof routes)[number]["path"];
