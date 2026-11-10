import { useEffect } from "react"
import { Navigate, Route, Routes, useLocation } from "react-router-dom"

import { AppLayout } from "@/layouts/AppLayout"
import Dictionaries from "@/pages/Dictionaries"
import { Eval } from "@/pages/Eval"
import { EvalCompare } from "@/pages/EvalCompare"
import { EvalRun } from "@/pages/EvalRun"
import Login from "@/pages/Login"
import Playground from "@/pages/Playground"
import Policies from "@/pages/Policies"
import Settings from "@/pages/Settings"
import { homeForRole, useAuthStore } from "@/stores/auth"

function ProtectedLayout() {
  const token = useAuthStore((state) => state.token)
  const user = useAuthStore((state) => state.user)
  const status = useAuthStore((state) => state.status)
  const hydrate = useAuthStore((state) => state.hydrate)
  const location = useLocation()

  useEffect(() => {
    if (status === "idle") void hydrate()
  }, [hydrate, status])

  if (status === "idle" || status === "loading") {
    return <main className="route-loading" role="status">正在驗證工作階段…</main>
  }
  if (!token || !user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />
  }
  return <AppLayout />
}

function Placeholder({ title }: { title: string }) {
  return <section className="page-placeholder"><p>功能區</p><h1>{title}</h1><span>此頁面尚未實作。</span></section>
}

function IndexRedirect() {
  const user = useAuthStore((state) => state.user)
  return <Navigate to={user ? homeForRole(user.role) : "/login"} replace />
}

function SettingsRoute() {
  const role = useAuthStore((state) => state.user?.role)
  return role === "admin" ? <Settings /> : <Navigate to={role ? homeForRole(role) : "/login"} replace />
}

export default function AppRouter() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<ProtectedLayout />}>
        <Route index element={<IndexRedirect />} />
        <Route path="chat" element={<Placeholder title="受保護聊天" />} />
        <Route path="playground" element={<Playground />} />
        <Route path="dashboard" element={<Placeholder title="監控儀表板" />} />
        <Route path="events/*" element={<Placeholder title="事件調查" />} />
        <Route path="review" element={<Placeholder title="待審佇列" />} />
        <Route path="policies" element={<Policies />} />
        <Route path="dictionaries" element={<Dictionaries />} />
        <Route path="knowledge" element={<Placeholder title="知識庫" />} />
        <Route path="eval" element={<Eval />} />
        <Route path="eval/runs/:id" element={<EvalRun />} />
        <Route path="eval/compare" element={<EvalCompare />} />
        <Route path="settings" element={<SettingsRoute />} />
        <Route path="api-keys" element={<Placeholder title="API 金鑰" />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
