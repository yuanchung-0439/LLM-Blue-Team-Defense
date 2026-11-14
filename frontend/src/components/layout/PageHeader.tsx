import type { ReactNode } from "react"

interface PageHeaderProps {
  id?: string
  kicker?: string
  title: ReactNode
  level?: 1 | 2
  description?: ReactNode
  actions?: ReactNode
}

export function PageHeader({ id, kicker, title, level = 1, description, actions }: PageHeaderProps) {
  const Heading = level === 1 ? "h1" : "h2"

  return (
    <header className="page-header">
      <div className="page-header__content">
        {kicker && <span className="page-header__kicker">{kicker}</span>}
        <Heading id={id} className="page-header__title">{title}</Heading>
        {description && <p className="page-header__description">{description}</p>}
      </div>
      {actions && <div className="page-header__actions">{actions}</div>}
    </header>
  )
}
