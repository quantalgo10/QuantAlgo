import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { buildApiUrl } from "../utils/env"
import { useAuth } from "../contexts/AuthContext"

const BrokerLogin = () => {
  const { user } = useAuth()
  const [status, setStatus] = useState({ phase: "idle", message: "" })

  useEffect(() => {
    document.body.classList.remove("auth-body")
  }, [])

  const startAngelOneAuth = async () => {
    if (!user) {
      setStatus({ phase: "error", message: "Sign in with your QuantAlgo account first." })
      return
    }
    setStatus({ phase: "loading", message: "Redirecting you to AngelOne..." })
    try {
      const response = await fetch(buildApiUrl("/api/brokers/angel/login-url"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ username: user.username }),
      })
      const payload = await response.json().catch(() => ({}))
      if (!response.ok || !payload.url) {
        throw new Error(payload.detail || "Unable to start broker login")
      }
      setStatus({ phase: "redirect", message: "AngelOne window opening..." })
      window.location.href = payload.url
    } catch (error) {
      const message = error instanceof Error ? error.message : "Broker login failed"
      setStatus({ phase: "error", message })
    }
  }

  return (
    <div className="auth-page">
      <section className="auth-shell" aria-labelledby="broker-heading">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center mb-4 animate-float">
            <img src="/QA_Logo_PNG.png" alt="QuantAlgo logo" className="h-16 w-auto drop-shadow-[0_0_15px_rgba(124,58,237,0.5)]" />
          </div>
          <h1 id="broker-heading" className="text-2xl font-bold tracking-tight mb-1 text-white">Broker / SSO</h1>
          <p className="text-sm text-dark-muted">Secure connection to your trading partner</p>
        </div>

        <div className="bg-dark-surface border border-dark-border rounded-2xl p-5 text-dark-muted mb-6 text-sm">
          <p className="mb-3">
            Connect your AngelOne account using SmartAPI. We never see your password—the broker
            redirects you back with a secure token.
          </p>
          <ul className="list-disc pl-5 space-y-1">
            <li>Click connect to launch the official AngelOne login page.</li>
            <li>Complete the OTP / Client ID flow in their portal.</li>
            <li>AngelOne redirects back here and QuantAlgo stores the secure token.</li>
          </ul>
        </div>

        {status.phase === "error" && (
          <div className="mb-6 p-4 rounded-xl bg-loss/10 border border-loss/20 text-loss text-sm">
            {status.message}
          </div>
        )}
        {status.phase === "loading" && (
          <div className="mb-6 p-4 rounded-xl bg-profit/10 border border-profit/20 text-profit text-sm">
            {status.message}
          </div>
        )}

        <button
          className="w-full btn-primary py-3 text-base font-semibold shadow-glow-primary"
          type="button"
          onClick={startAngelOneAuth}
          disabled={status.phase === "loading"}
        >
          {status.phase === "loading" ? "Contacting AngelOne..." : "Connect AngelOne SmartAPI"}
        </button>

        <div className="mt-8 pt-6 border-t border-dark-border text-center text-sm text-dark-muted">
          Need to review settings?
          <div className="mt-3">
            <Link className="btn btn-secondary w-full justify-center" to="/settings">
              Go back to dashboard
            </Link>
          </div>
        </div>
      </section>
    </div>
  )
}

export default BrokerLogin
