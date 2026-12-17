import { useEffect, useState } from "react"
import type { ReactNode } from "react"

interface TableFullscreenContainerProps {
  title?: string
  children: ReactNode
  className?: string
}

export function TableFullscreenContainer({ title, children, className }: TableFullscreenContainerProps) {
  const [isFullscreen, setIsFullscreen] = useState(false)

  useEffect(() => {
    if (!isFullscreen) return
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = "hidden"

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsFullscreen(false)
      }
    }
    window.addEventListener("keydown", onKeyDown)

    return () => {
      document.body.style.overflow = prevOverflow
      window.removeEventListener("keydown", onKeyDown)
    }
  }, [isFullscreen])

  const rootClass = [
    "table-fs-container",
    isFullscreen ? "is-fullscreen" : "",
    className || "",
  ]
    .filter(Boolean)
    .join(" ")

  return (
    <div className={rootClass}>
      <div className="table-fs-bar">
        {isFullscreen && title ? <strong className="table-fs-title">{title}</strong> : <span />}
        <button
          type="button"
          className="button button-quiet table-fs-btn"
          onClick={() => setIsFullscreen((prev) => !prev)}
          title={isFullscreen ? "Salir de pantalla completa (Esc)" : "Ver tabla en pantalla completa"}
        >
          {isFullscreen ? (
            <>
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M8 3v3a2 2 0 0 1-2 2H3" />
                <path d="M21 8h-3a2 2 0 0 1-2-2V3" />
                <path d="M3 16h3a2 2 0 0 1 2 2v3" />
                <path d="M16 21v-3a2 2 0 0 1 2-2h3" />
              </svg>
              <span>Salir de pantalla completa</span>
            </>
          ) : (
            <>
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M15 3h6v6" />
                <path d="M9 21H3v-6" />
                <path d="M21 3l-7 7" />
                <path d="M3 21l7-7" />
              </svg>
              <span>Pantalla completa</span>
            </>
          )}
        </button>
      </div>
      <div className="table-fs-body">{children}</div>
    </div>
  )
}
