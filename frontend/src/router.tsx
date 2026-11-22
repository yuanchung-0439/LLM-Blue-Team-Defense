import { useEffect } from "react"
import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom"

import { PageHeader } from "@/components/layout/PageHeader"
import { AppLayout } from "@/layouts/AppLayout"
import Chat from "@/pages/Chat"
import Dashboard from "@/pages/Dashboard"
import Dictionaries from "@/pages/Dictionaries"
import { Eval } from "@/pages/Eval"
import { EvalCompare } from "@/pages/EvalCompare"
import { EvalRun } from "@/pages/EvalRun"
import EventDetail from "@/pages/EventDetail"
import Events from "@/pages/Events"
import Flywheel from "@/pages/Flywheel"
import Knowledge from "@/pages/Knowledge"
import Login from "@/pages/Login"
import Playground from "@/pages/Playground"
import Policies from "@/pages/Policies"
import Review from "@/pages/Review"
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
  return <AppLayout key={user.id} />
}

function Placeholder({ title }: { title: string }) {
  return <section className="card page-placeholder"><PageHeader kicker="功能區" title={title} description="此頁面尚未實作。" /></section>
}

function IndexRedirect() {
  const user = useAuthStore((state) => state.user)
  return <Navigate to={user ? homeForRole(user.role) : "/login"} replace />
}

function SettingsRoute() {
  const role = useAuthStore((state) => state.user?.role)
  return role === "admin" ? <Settings /> : <Navigate to={role ? homeForRole(role) : "/login"} replace />
}

function MonitoringRoute() {
  const role = useAuthStore((state) => state.user?.role)
  return role === "admin" || role === "analyst" ? <Outlet /> : <Navigate to="/chat" replace />
}

export default function AppRouter() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<ProtectedLayout />}>
        <Route index element={<IndexRedirect />} />
        <Route path="chat" element={<Chat />} />
        <Route path="playground" element={<Playground />} />
        <Route element={<MonitoringRoute />}>
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="events" element={<Events />} />
          <Route path="events/:requestId" element={<EventDetail />} />
          <Route path="review" element={<Review />} />
          <Route path="flywheel" element={<Flywheel />} />
          <Route path="knowledge" element={<Knowledge />} />
        </Route>
        <Route path="policies" element={<Policies />} />
        <Route path="dictionaries" element={<Dictionaries />} />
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
