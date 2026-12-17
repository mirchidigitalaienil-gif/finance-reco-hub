import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";

import { CHANGE_PASSWORD, RequireLogin } from "./auth";
import { Layout } from "./components/Layout";
import { ToastProvider } from "./components/toast";
import "./index.css";
import { CmsRecoPage } from "./pages/cmsreco/CmsRecoPage";
import { CmsRunPage } from "./pages/cmsreco/CmsRunPage";
import { CmsRuns } from "./pages/cmsreco/CmsRuns";
import { BankNew } from "./pages/bank/BankNew";
import { BankRegister } from "./pages/bank/BankRegister";
import { BankRunPage } from "./pages/bank/BankRun";
import { BankRuns } from "./pages/bank/BankRuns";
import { BankSettingsPage } from "./pages/bank/BankSettingsPage";
import { UsersPage } from "./pages/admin/Users";
import { ChangePassword } from "./pages/ChangePassword";
import { Home } from "./pages/Home";
import { Login } from "./pages/Login";
import { NewRun } from "./pages/NewRun";
import { NotFound } from "./pages/NotFound";
import { Rules } from "./pages/Rules";
import { RunDetail } from "./pages/RunDetail";
import { Runs } from "./pages/Runs";
import { CloseList } from "./pages/close/CloseList";
import { ClosePage } from "./pages/close/ClosePage";
import { Stage2Masters } from "./pages/stage2/Stage2Masters";
import { Stage2New } from "./pages/stage2/Stage2New";
import { Stage2RunPage } from "./pages/stage2/Stage2Run";
import { Stage2Runs } from "./pages/stage2/Stage2Runs";
import { Stage3New } from "./pages/stage3/Stage3New";
import { Stage3RunPage } from "./pages/stage3/Stage3Run";
import { Stage3Runs } from "./pages/stage3/Stage3Runs";

const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 15_000, refetchOnWindowFocus: false } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route
              element={
                <RequireLogin>
                  <Layout />
                </RequireLogin>
              }
            >
              <Route index element={<Home />} />
              <Route path="revenue" element={<Runs />} />
              <Route path="new" element={<NewRun />} />
              <Route path="runs/:id" element={<RunDetail />} />
              <Route path="rules" element={<Rules />} />
              <Route path="revenue/close" element={<CloseList />} />
              <Route path="revenue/close/:month" element={<ClosePage />} />
              <Route path="revenue/stage2" element={<Stage2Runs />} />
              <Route path="revenue/stage2/new" element={<Stage2New />} />
              <Route path="revenue/stage2/runs/:id" element={<Stage2RunPage />} />
              <Route path="revenue/stage2/masters" element={<Stage2Masters />} />
              <Route path="revenue/stage3" element={<Stage3Runs />} />
              <Route path="revenue/stage3/new" element={<Stage3New />} />
              <Route path="revenue/stage3/runs/:id" element={<Stage3RunPage />} />
              <Route path="bank" element={<BankRuns />} />
              <Route path="bank/new" element={<BankNew />} />
              <Route path="bank/runs/:id" element={<BankRunPage />} />
              <Route path="bank/register" element={<BankRegister />} />
              <Route path="bank/settings" element={<BankSettingsPage />} />
              <Route path="bank/cms" element={<CmsRecoPage />} />
              <Route path="bank/cms/runs" element={<CmsRuns />} />
              <Route path="bank/cms/runs/:id" element={<CmsRunPage />} />
              <Route path="admin/users" element={<UsersPage />} />
              <Route path={CHANGE_PASSWORD.slice(1)} element={<ChangePassword />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
);
