import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { AuthProvider, RequireAuth } from "./auth/AuthProvider";
import { Layout } from "./components/Layout";
import { Dashboard } from "./pages/Dashboard";
import { Projects } from "./pages/Projects";
import { Requirements } from "./pages/Requirements";
import { Workspace } from "./pages/Workspace";
import { Profile, Settings } from "./pages/Account";
import { Specification } from "./pages/Documents";
import { Clarification, Evidence, Intelligence } from "./pages/Insights";
import { Project, Review } from "./pages/Work";
import { SignIn } from "./pages/SignIn";
import { getPref, setPref } from "./prefs";
import "./styles/theme.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/sign-in" element={<SignIn />} />
          <Route element={<RequireAuth />}>
            <Route element={<Layout />}>
              <Route path="/" element={<Workspace />} />
              <Route path="/dashboard" element={<Dashboard />} />
              <Route path="/requirements" element={<Requirements />} />
              <Route path="/intelligence" element={<Intelligence />} />
              <Route path="/evidence" element={<Evidence />} />
              <Route path="/clarification-studio" element={<Clarification />} />
              <Route path="/specification" element={<Specification />} />
              <Route path="/project" element={<Project />} />
              <Route path="/projects" element={<Projects />} />
              <Route path="/profile" element={<Profile />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="/review" element={<Review />} />
            </Route>
          </Route>
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  </StrictMode>,
);

setPref("theme", getPref("theme", "dark"));
