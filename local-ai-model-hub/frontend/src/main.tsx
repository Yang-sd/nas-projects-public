import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import { routes } from "./routes";

function Screen({ title }: { title: string }) {
  return <main><h1>{title}</h1><section aria-live="polite" /> </main>;
}

function App() {
  return <BrowserRouter><div className="shell"><nav aria-label="Primary">{routes.map((route) => <NavLink key={route.path} to={route.path}>{route.label}</NavLink>)}</nav><Routes>{routes.map((route) => <Route key={route.path} path={route.path} element={<Screen title={route.label} />} />)}</Routes></div></BrowserRouter>;
}

createRoot(document.getElementById("root")!).render(<React.StrictMode><App /></React.StrictMode>);
