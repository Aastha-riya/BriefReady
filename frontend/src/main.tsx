import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { AuthProvider, RequireAuth } from "./auth/AuthProvider";
import { Layout } from "./components/Layout";
import { pages } from "./pages";
import { NotPorted } from "./pages/NotPorted";
import { Dashboard } from "./pages/Dashboard";
import { Projects } from "./pages/Projects";
import { Requirements } from "./pages/Requirements";
import { Workspace } from "./pages/Workspace";
import { SignIn } from "./pages/SignIn";
import "./styles/theme.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/sign-in" element={<SignIn />} />
          <Route element={<RequireAuth />}>
            <Route element={<Layout />}>
              {pages.map((p) => (
                <Route key={p.path} path={p.path} element={p.title === "Dashboard" ? <Dashboard /> : p.title === "Workspace" ? <Workspace /> : p.title === "Projects" ? <Projects /> : p.title === "Requirements" ? <Requirements />
                  : <NotPorted title={p.title} />} />
              ))}
            </Route>
          </Route>
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  </StrictMode>,
);
