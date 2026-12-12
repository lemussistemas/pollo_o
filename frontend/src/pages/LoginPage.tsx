import { useState } from "react"
import type { FormEvent } from "react"

import { ApiError } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"

const STEPS = [
  "El producto entra a la bodega seca y se carga al sistema.",
  "Salen 3 camiones y 1 motocarga hacia los cinco puntos.",
  "Cada punto factura con su CAI. En ruta se imprime y se sincroniza al tener internet.",
  "Al regreso se vuelve a inventariar. Lo dañado sale del inventario.",
]

export function LoginPage() {
  const { login } = useAuth()
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState("")
  const [pending, setPending] = useState(false)

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError("")
    setPending(true)
    try {
      await login(username, password)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo iniciar sesión.")
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="login">
      <section className="login-story">
        <div className="login-brand-banner">
          <img src="/logos/deposito-olanchito.jpg" alt="Depósito Olanchito" className="login-logo-main" />
        </div>
        <p className="eyebrow">Sistema Empresarial de Gestión</p>
        <h1>Bodega, distribución, facturación e informes del depósito.</h1>
        <ol className="story-list">
          {STEPS.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        <div className="login-partners">
          <span className="login-partner-card">
            <img src="/logos/pollo-rey.jpg" alt="Pollo Rey" />
          </span>
          <span className="login-partner-card">
            <img src="/logos/toledo.jpg" alt="Toledo" />
          </span>
        </div>
      </section>
      <section className="login-panel">
        <form className="login-card" onSubmit={onSubmit}>
          <p className="eyebrow">Entrar</p>
          <h2>Tu rol define qué puedes hacer hoy.</h2>
          <label>
            Usuario
            <input
              name="username"
              autoComplete="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              required
            />
          </label>
          <label>
            Contraseña
            <div className="relative flex items-center">
              <input
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                className="w-full pr-20"
                required
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                className="absolute right-2 rounded px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                aria-label={showPassword ? "Ocultar contraseña" : "Mostrar contraseña"}
              >
                {showPassword ? "Ocultar" : "Mostrar"}
              </button>
            </div>
          </label>
          {error ? (
            <p className="notice" role="alert">
              {error}
            </p>
          ) : null}
          <button className="button" type="submit" disabled={pending}>
            {pending ? "Entrando…" : "Entrar"}
          </button>
        </form>
      </section>
    </div>
  )
}
