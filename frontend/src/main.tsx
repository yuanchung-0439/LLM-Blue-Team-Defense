import React from "react"
import ReactDOM from "react-dom/client"
import { BrowserRouter } from "react-router-dom"

import { ApiQueryProvider } from "@/api/query"
import "@/index.css"
import AppRouter from "@/router"

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ApiQueryProvider>
      <BrowserRouter>
        <AppRouter />
      </BrowserRouter>
    </ApiQueryProvider>
  </React.StrictMode>,
)
