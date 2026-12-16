import { Navigate, Route, Routes } from "react-router-dom";

import AppShell from "./components/AppShell";
import DashboardPage from "./pages/DashboardPage";
import FaceSwapPage from "./pages/FaceSwapPage";
import MyCreationsPage from "./pages/MyCreationsPage";
import MyFacesPage from "./pages/MyFacesPage";
import MyUploadsPage from "./pages/MyUploadsPage";
import MediaSwapPage from "./pages/MediaSwapPage";
import AIToolsPage from "./pages/AIToolsPage";
import NotFoundPage from "./pages/NotFoundPage";
import SharedCreationPage from "./pages/SharedCreationPage";
import SettingsPage from "./pages/SettingsPage";
import { ThemeProvider } from "./components/ThemeProvider";
import { ToastProvider } from "./components/ToastProvider";

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <Routes>
          <Route path="shared/:token" element={<SharedCreationPage />} />
          <Route element={<AppShell />}>
            <Route index element={<Navigate to="/dashboard" replace />} />
            <Route path="dashboard" element={<DashboardPage />} />
            <Route path="face-swap" element={<FaceSwapPage />} />
            <Route path="face-swap/tasks/:taskId" element={<FaceSwapPage />} />
            <Route path="media-swap" element={<MediaSwapPage />} />
            <Route path="media-swap/tasks/:taskId" element={<MediaSwapPage />} />
            <Route path="ai-tools" element={<AIToolsPage />} />
            <Route path="ai-tools/:tool" element={<AIToolsPage />} />
            <Route path="my-faces" element={<MyFacesPage />} />
            <Route path="my-faces/:resourceId" element={<MyFacesPage />} />
            <Route path="my-uploads" element={<MyUploadsPage />} />
            <Route path="my-uploads/:resourceId" element={<MyUploadsPage />} />
            <Route path="my-creations" element={<MyCreationsPage />} />
            <Route path="my-creations/:resourceId" element={<MyCreationsPage />} />
            <Route path="settings" element={<Navigate to="/settings/output" replace />} />
            <Route path="settings/:section" element={<SettingsPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </ToastProvider>
    </ThemeProvider>
  );
}
