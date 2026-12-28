import { useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import AdminLayout from "./components/AdminLayout";
import LoginPage from "./pages/LoginPage";
import ApiKeysPage from "./pages/ApiKeysPage";
import ModelsPage from "./pages/ModelsPage";
import ProvidersPage from "./pages/ProvidersPage";
import RolesPage from "./pages/RolesPage";
import UsagePage from "./pages/UsagePage";
import UsageLogsPage from "./pages/UsageLogsPage";

export default function App() {
  const [token, setToken] = useState(() =>
    localStorage.getItem("sp1-admin-token"),
  );

  useEffect(() => {
    const handleUnauthorized = () => {
      localStorage.removeItem("sp1-admin-token");
      setToken(null);
    };
    window.addEventListener("sp1:unauthorized", handleUnauthorized);
    return () => window.removeEventListener("sp1:unauthorized", handleUnauthorized);
  }, []);

  if (!token) {
    return (
      <LoginPage
        onLoggedIn={(accessToken) => {
          localStorage.setItem("sp1-admin-token", accessToken);
          setToken(accessToken);
        }}
      />
    );
  }

  return (
    <Routes>
      <Route
        element={
          <AdminLayout
            onLogout={() => {
              localStorage.removeItem("sp1-admin-token");
              setToken(null);
            }}
          />
        }
      >
        <Route index element={<UsagePage />} />
        <Route path="providers" element={<ProvidersPage />} />
        <Route path="models" element={<ModelsPage />} />
        <Route path="roles" element={<RolesPage />} />
        <Route path="api-keys" element={<ApiKeysPage />} />
        <Route path="usage-logs" element={<UsageLogsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
