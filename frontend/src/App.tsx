import { Activity, ShieldCheck } from "lucide-react"
import { Route, Routes } from "react-router-dom"

function HomePage() {
  return (
    <main className="app-shell">
      <section className="status-panel" aria-labelledby="app-title">
        <div className="mark" aria-hidden="true">
          <ShieldCheck size={34} strokeWidth={1.75} />
        </div>
        <div>
          <p className="system-name">LLM 藍隊防禦閘道</p>
          <h1 id="app-title">前端工作區已就緒</h1>
          <p className="description">
            React、路由、查詢快取與 Tailwind 已完成初始化，後續頁面會由各功能任務逐步接入。
          </p>
          <div className="status-line" role="status">
            <Activity size={18} aria-hidden="true" />
            <span>開發環境</span>
          </div>
        </div>
      </section>
    </main>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="*" element={<HomePage />} />
    </Routes>
  )
}
