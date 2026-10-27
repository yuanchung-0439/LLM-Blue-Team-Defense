import { LockKeyhole, ShieldCheck, UserRound } from "lucide-react"
import { type FormEvent, useState } from "react"
import { useNavigate } from "react-router-dom"

import type { Role } from "@/api/types"
import { homeForRole, useAuthStore } from "@/stores/auth"
import "@/styles/theme.css"
import "@/styles/login.css"

const demoAccounts: { role: Role; label: string; username: string; password: string }[] = [
  { role: "user", label: "一般使用者", username: "user01", password: import.meta.env.VITE_DEMO_USER_PASSWORD ?? "" },
  { role: "analyst", label: "分析師", username: "analyst", password: import.meta.env.VITE_DEMO_ANALYST_PASSWORD ?? "" },
  { role: "admin", label: "管理員", username: "admin", password: import.meta.env.VITE_DEMO_ADMIN_PASSWORD ?? "" },
]

export default function Login() {
  const login = useAuthStore((state) => state.login)
  const status = useAuthStore((state) => state.status)
  const error = useAuthStore((state) => state.error)
  const navigate = useNavigate()
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [demoError, setDemoError] = useState<string | null>(null)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setDemoError(null)
    try {
      const user = await login(username, password)
      navigate(homeForRole(user.role), { replace: true })
    } catch {
      // Store 已提供可行動的錯誤訊息。
    }
  }

  const demoLogin = async (account: (typeof demoAccounts)[number]) => {
    if (!account.password) {
      setDemoError(`尚未設定 ${account.label}的 Demo 密碼`)
      return
    }
    setUsername(account.username)
    setPassword(account.password)
    try {
      const user = await login(account.username, account.password)
      navigate(homeForRole(user.role), { replace: true })
    } catch {
      // Store 已提供可行動的錯誤訊息。
    }
  }

  return (
    <main className="login-page">
      <section className="login-intro" aria-labelledby="login-title">
        <div className="login-brand"><ShieldCheck size={26} aria-hidden="true" /> LLM Blue Team Defense</div>
        <p className="login-kicker">每一次模型請求，都有清楚可追溯的防線。</p>
        <h1 id="login-title">進入防禦控制台</h1>
        <div className="decision-legend" aria-label="防禦決策圖例">
          <span className="decision allow">✓ 放行</span>
          <span className="decision sanitize">✎ 遮罩</span>
          <span className="decision flag">⚑ 待審</span>
          <span className="decision block">✕ 阻擋</span>
        </div>
      </section>
      <section className="login-panel" aria-label="登入表單">
        <div><h2>登入</h2><p>使用管理端帳號繼續。</p></div>
        <form onSubmit={submit}>
          <label><span>帳號</span><span className="field"><UserRound size={18} aria-hidden="true" /><input autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} required /></span></label>
          <label><span>密碼</span><span className="field"><LockKeyhole size={18} aria-hidden="true" /><input type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required /></span></label>
          {(error || demoError) && <p className="form-error" role="alert">{demoError || error}</p>}
          <button className="login-button" type="submit" disabled={status === "loading"}>{status === "loading" ? "驗證中…" : "登入控制台"}</button>
        </form>
        {import.meta.env.VITE_DEMO_MODE === "true" && (
          <div className="demo-logins"><p>Demo 快速登入</p><div>{demoAccounts.map((account) => <button key={account.role} type="button" onClick={() => void demoLogin(account)}>{account.label}</button>)}</div></div>
        )}
      </section>
    </main>
  )
}
