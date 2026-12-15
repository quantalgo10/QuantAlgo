import { useEffect } from "react"
import { Link, useSearchParams } from "react-router-dom"

const BrokerSuccess = () => {
  const [searchParams] = useSearchParams()
  const status = searchParams.get("status")
  const reason = searchParams.get("reason")
  const broker = (searchParams.get("broker") || "AngelOne").toUpperCase()
  const isSuccess = status === "success"

  useEffect(() => {
    document.body.classList.remove("auth-body")
  }, [])

  const statusMessage = isSuccess
    ? `${broker} connected successfully.`
    : "We could not complete the broker handshake."

  return (
    <div className="auth-page">
      <section className="auth-shell" aria-labelledby="broker-success">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center mb-4 animate-float">
            <img src="/QA_Logo_PNG.png" alt="QuantAlgo logo" className="h-16 w-auto drop-shadow-[0_0_15px_rgba(124,58,237,0.5)]" />
          </div>
          <h1 id="broker-success" className="text-2xl font-bold tracking-tight mb-1 text-white">Broker Status</h1>
          <p className="text-sm text-dark-muted">{isSuccess ? "Integration complete" : "Action required"}</p>
        </div>

        <div className={`mb-6 p-4 rounded-xl border flex items-start gap-3 ${isSuccess ? 'bg-profit/10 border-profit/20 text-profit' : 'bg-loss/10 border-loss/20 text-loss'}`}>
          <div className="text-sm font-medium">
            <strong>{statusMessage}</strong>
            {!isSuccess && reason && <p className="mt-1 opacity-90">Reason: {reason}</p>}
            {!isSuccess && !reason && (
              <p className="mt-1 opacity-90">Please retry or contact support if the issue persists.</p>
            )}
          </div>
        </div>

        <div className="bg-dark-surface border border-dark-border rounded-2xl p-5 text-dark-muted mb-6 text-sm">
          <p className="mb-3 font-semibold text-white">Next steps</p>
          <ul className="list-disc pl-5 space-y-1">
            {isSuccess ? (
              <li>Review Settings → Integrations to verify the new connection.</li>
            ) : (
              <>
                <li>Ensure the AngelOne login completed in the popup window.</li>
                <li>Check that your SmartAPI key/secret are configured in the backend.</li>
                <li>Try reconnecting or reach out to QuantAlgo support.</li>
              </>
            )}
          </ul>
        </div>

        <Link className="w-full btn-primary py-3 text-base font-semibold shadow-glow-primary text-center block" to="/settings">
          Back to Settings
        </Link>
      </section>
    </div>
  )
}

export default BrokerSuccess
