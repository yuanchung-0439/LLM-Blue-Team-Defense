import {
  Activity,
  Bell,
  BellOff,
  Beaker,
  BookOpen,
  BookText,
  ChevronDown,
  FlaskConical,
  Gauge,
  KeyRound,
  ListChecks,
  LogOut,
  MessageSquareText,
  RefreshCcw,
  ScanSearch,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
} from "lucide-react"
import type { LucideIcon } from "lucide-react"
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom"

import { useSystemInfo } from "@/api/hooks"
import type { Role } from "@/api/types"
import { LiveEventContext, useSecurityAlerts } from "@/components/events/liveEvents"
import { LiveToast } from "@/components/LiveToast"
import { useActivePolicy } from "@/components/policy/api"
import { ScriptBar } from "@/demo/ScriptBar"
import { usePresentationHotkeys } from "@/demo/usePresentationHotkeys"
import { useAuthStore } from "@/stores/auth"
import "@/styles/theme.css"
import "@/styles/layout.css"

interface NavItem {
  label: string
  path: string
  icon: LucideIcon
  roles: Role[]
  readonlyForAnalyst?: boolean
}

const sections: { label: string; items: NavItem[] }[] = [
  {
    label: "使用",
    items: [
      { label: "受保護聊天", path: "/chat", icon: MessageSquareText, roles: ["user", "analyst", "admin"] },
      { label: "攻防演練台", path: "/playground", icon: FlaskConical, roles: ["user", "analyst", "admin"] },
    ],
  },
  {
    label: "監控",
    items: [
      { label: "監控儀表板", path: "/dashboard", icon: Gauge, roles: ["analyst", "admin"] },
      { label: "事件調查", path: "/events", icon: ScanSearch, roles: ["analyst", "admin"] },
      { label: "待審佇列", path: "/review", icon: Activity, roles: ["analyst", "admin"] },
      { label: "稽核紀錄", path: "/audit-logs", icon: ListChecks, roles: ["admin"] },
    ],
  },
  {
    label: "防禦設定",
    items: [
      { label: "策略管理", path: "/policies", icon: SlidersHorizontal, roles: ["analyst", "admin"], readonlyForAnalyst: true },
      { label: "詞庫管理", path: "/dictionaries", icon: BookText, roles: ["analyst", "admin"], readonlyForAnalyst: true },
      { label: "知識庫", path: "/knowledge", icon: BookOpen, roles: ["analyst", "admin"], readonlyForAnalyst: true },
    ],
  },
  {
    label: "評測",
    items: [
      { label: "資料飛輪", path: "/flywheel", icon: RefreshCcw, roles: ["analyst", "admin"] },
      { label: "評測中心", path: "/eval", icon: Beaker, roles: ["analyst", "admin"] },
      { label: "系統設定", path: "/settings", icon: Settings, roles: ["admin"] },
      { label: "API 金鑰", path: "/api-keys", icon: KeyRound, roles: ["admin"] },
    ],
  },
]

export function AppLayout() {
  const user = useAuthStore((state) => state.user)
  const logout = useAuthStore((state) => state.logout)
  const navigate = useNavigate()
  const active = useActivePolicy(Boolean(user))
  const canMonitor = user?.role === "admin" || user?.role === "analyst"
  const systemInfo = useSystemInfo(canMonitor)
  const { events, status, toasts, muted, unread, toggleMute, dismiss, clearUnread } = useSecurityAlerts(canMonitor)
  usePresentationHotkeys()
  if (!user) return null

  const signOut = () => {
    logout()
    navigate("/login", { replace: true })
  }

  const policyLabel = active.data?.policy_name
    ? `${active.data.policy_name} v${active.data.version}`
    : "—"
  const model = canMonitor ? systemInfo.data?.default_model : undefined
  const modelLabel = model?.replace(/^ollama\//, "") || "—"
  const AlertIcon = muted ? BellOff : Bell

  return (
    <div className="workspace-shell">
      <header className="top-bar">
        <NavLink className="brand" aria-label="LLM Blue Team" to={user.role === "user" ? "/chat" : "/dashboard"}>
          <ShieldCheck className="brand-mark" size={22} strokeWidth={2} aria-hidden="true" />
          <span className="brand-copy"><strong>LLM Blue Team</strong><small className="sr-only">藍隊防禦閘道</small></span>
        </NavLink>
        <div className="top-bar-context" aria-label="目前執行環境">
          <span className="policy-chip">策略 <b>{policyLabel}</b><span className="chip-dot" aria-hidden="true" /></span>
          <span className="model-chip">模型 {modelLabel}<ChevronDown size={14} aria-hidden="true" /></span>
          <span className="live-chip"><span className="live-chip__dot" aria-hidden="true" />Live</span>
        </div>
        <div className="account">
          {canMonitor && <div className="alert-controls">
            <button type="button" className="icon-button" aria-pressed={muted} aria-label="告警靜音" title="告警靜音" onClick={toggleMute}>
              <AlertIcon size={17} aria-hidden="true" />
            </button>
            {unread > 0 && <Link
              className="alert-unread" to="/events" aria-label={`未讀告警 ${unread} 則`} onClick={clearUnread}
            >{unread}</Link>}
          </div>}
          <span className="account__name">{user.username}<small>{user.role}</small></span>
          <button type="button" className="icon-button" aria-label="登出" title="登出" onClick={signOut}><LogOut size={17} aria-hidden="true" /></button>
        </div>
      </header>
      <aside className="side-rail" aria-label="主要導覽">
        {sections.map((section) => {
          const visible = section.items.filter((item) => item.roles.includes(user.role))
          if (!visible.length) return null
          return (
            <nav key={section.label} aria-label={section.label}>
              <p>{section.label}</p>
              {visible.map((item) => {
                const Icon = item.icon
                const readonly = user.role === "analyst" && item.readonlyForAnalyst
                return (
                  <NavLink key={item.path} to={item.path} aria-label={`${item.label}${readonly ? "（唯讀）" : ""}`}>
                    <Icon size={18} aria-hidden="true" />
                    <span>{item.label}{readonly ? "（唯讀）" : ""}</span>
                  </NavLink>
                )
              })}
            </nav>
          )
        })}
      </aside>
      <main className="workspace-main">
        <LiveEventContext.Provider value={{ events, status }}><Outlet /></LiveEventContext.Provider>
      </main>
      {canMonitor && !muted && <LiveToast items={toasts} onDismiss={dismiss} />}
      <ScriptBar />
    </div>
  )
}
