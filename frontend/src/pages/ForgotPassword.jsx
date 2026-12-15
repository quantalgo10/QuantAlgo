import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { buildApiUrl } from "../utils/env";
import { AlertTriangle, CheckCircle, Key, Lock, User, Mail } from "lucide-react";

const ForgotPassword = () => {
  useEffect(() => {
    document.body.classList.remove("auth-body");
  }, []);

  const [requestUsername, setRequestUsername] = useState("");
  const [requestMessage, setRequestMessage] = useState("");
  const [requestError, setRequestError] = useState("");
  const [requestLoading, setRequestLoading] = useState(false);
  const [debugToken, setDebugToken] = useState("");

  const [resetForm, setResetForm] = useState({
    token: "",
    password: "",
    confirmPassword: "",
  });
  const [resetMessage, setResetMessage] = useState("");
  const [resetError, setResetError] = useState("");
  const [resetLoading, setResetLoading] = useState(false);

  const handleResetChange = (event) => {
    const { name, value } = event.target;
    setResetForm((prev) => ({
      ...prev,
      [name]: value,
    }));
  };

  const handleRequestSubmit = async (event) => {
    event.preventDefault();
    setRequestError("");
    setRequestMessage("");
    setDebugToken("");
    setRequestLoading(true);

    try {
      const response = await fetch(buildApiUrl("/api/auth/forgot-password"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ username: requestUsername.trim() }),
      });

      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = payload && (payload.detail || payload.error);
        throw new Error(detail || "Unable to start reset flow.");
      }

      const message = payload?.message || "If the username exists, we'll email reset instructions.";
      setRequestMessage(message);
      if (payload?.debug_token) {
        setDebugToken(payload.debug_token);
      }
      setRequestUsername("");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Unable to start reset flow.";
      setRequestError(message);
    } finally {
      setRequestLoading(false);
    }
  };

  const handleResetSubmit = async (event) => {
    event.preventDefault();
    setResetError("");
    setResetMessage("");

    if (resetForm.password !== resetForm.confirmPassword) {
      setResetError("Passwords do not match.");
      return;
    }

    setResetLoading(true);
    try {
      const response = await fetch(buildApiUrl("/api/auth/reset-password"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          token: resetForm.token.trim(),
          new_password: resetForm.password,
        }),
      });

      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = payload && (payload.detail || payload.error);
        throw new Error(detail || "Unable to reset password.");
      }

      setResetMessage(payload?.message || "Password updated. You can now sign in with the new password.");
      setResetForm({ token: "", password: "", confirmPassword: "" });
    } catch (err) {
      const message = err instanceof Error ? err.message : "Unable to reset password.";
      setResetError(message);
    } finally {
      setResetLoading(false);
    }
  };

  return (
    <div className="auth-page">
      {/* Background Elements */}
      <div className="absolute top-0 left-0 w-full h-full overflow-hidden pointer-events-none z-0">
        <div className="absolute top-[-20%] left-[20%] w-[60%] h-[60%] bg-primary/10 rounded-full blur-[120px] animate-pulse-slow" />
        <div className="absolute bottom-[-20%] right-[20%] w-[60%] h-[60%] bg-warning/10 rounded-full blur-[120px] animate-pulse-slow delay-1000" />
      </div>

      <section className="auth-shell animate-fade-in max-w-lg" aria-labelledby="forgot-heading">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center mb-4 animate-float">
            <div className="p-3 bg-primary/10 rounded-2xl border border-primary/20 shadow-glow-primary">
              <Key className="h-8 w-8 text-primary" />
            </div>
          </div>
          <h1 id="forgot-heading" className="text-2xl font-bold tracking-tight mb-1 text-white">
            Reset Access
          </h1>
          <p className="text-sm text-dark-muted">Recover your account securely</p>
        </div>

        <div className="space-y-8">
          {/* Request Link Section */}
          <div className="space-y-4">
            <div className="flex items-center gap-2 mb-2">
              <div className="h-6 w-6 rounded-full bg-primary/20 flex items-center justify-center text-xs font-bold text-primary border border-primary/30">1</div>
              <h2 className="text-sm font-semibold text-white">Request Reset Link</h2>
            </div>

            <p className="text-xs text-dark-muted ml-8 mb-4">
              Enter your username and we'll email instructions.
            </p>

            {requestError && (
              <div className="ml-8 mb-4 p-3 rounded-lg bg-loss/10 border border-loss/20 flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 text-loss shrink-0 mt-0.5" />
                <p className="text-xs text-loss/90">{requestError}</p>
              </div>
            )}
            {requestMessage && (
              <div className="ml-8 mb-4 p-3 rounded-lg bg-profit/10 border border-profit/20 flex items-start gap-2">
                <CheckCircle className="w-4 h-4 text-profit shrink-0 mt-0.5" />
                <p className="text-xs text-profit/90">{requestMessage}</p>
              </div>
            )}
            {debugToken && (
              <div className="ml-8 mb-4 p-3 rounded-lg bg-warning/10 border border-warning/20">
                <p className="text-xs text-warning font-mono break-all">Dev Token: {debugToken}</p>
              </div>
            )}

            <form onSubmit={handleRequestSubmit} className="ml-8 space-y-3">
              <div className="relative group">
                <User className="absolute left-3 top-3 h-4 w-4 text-dark-muted group-focus-within:text-primary transition-colors" />
                <input
                  id="request-username"
                  name="request-username"
                  type="text"
                  placeholder="Enter your username"
                  required
                  value={requestUsername}
                  onChange={(event) => setRequestUsername(event.target.value)}
                  className="input pl-9 py-2.5 text-sm bg-dark-bg/50 focus:bg-dark-bg transition-colors"
                />
              </div>
              <button className="w-full btn-primary py-2.5 text-sm font-semibold shadow-glow-primary" type="submit" disabled={requestLoading}>
                {requestLoading ? "Sending..." : "Send Reset Link"}
              </button>
            </form>
          </div>

          <div className="relative">
            <div className="absolute inset-0 flex items-center">
              <div className="w-full border-t border-dark-border"></div>
            </div>
            <div className="relative flex justify-center">
              <span className="bg-dark-card px-2 text-xs text-dark-muted uppercase tracking-wider">Or</span>
            </div>
          </div>

          {/* Reset Password Section */}
          <div className="space-y-4">
            <div className="flex items-center gap-2 mb-2">
              <div className="h-6 w-6 rounded-full bg-secondary/20 flex items-center justify-center text-xs font-bold text-secondary border border-secondary/30">2</div>
              <h2 className="text-sm font-semibold text-white">Set New Password</h2>
            </div>

            <p className="text-xs text-dark-muted ml-8 mb-4">
              Paste the token you received and create a new password.
            </p>

            {resetError && (
              <div className="ml-8 mb-4 p-3 rounded-lg bg-loss/10 border border-loss/20 flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 text-loss shrink-0 mt-0.5" />
                <p className="text-xs text-loss/90">{resetError}</p>
              </div>
            )}
            {resetMessage && (
              <div className="ml-8 mb-4 p-3 rounded-lg bg-profit/10 border border-profit/20 flex items-start gap-2">
                <CheckCircle className="w-4 h-4 text-profit shrink-0 mt-0.5" />
                <p className="text-xs text-profit/90">{resetMessage}</p>
              </div>
            )}

            <form onSubmit={handleResetSubmit} className="ml-8 space-y-3">
              <div className="relative group">
                <Key className="absolute left-3 top-3 h-4 w-4 text-dark-muted group-focus-within:text-secondary transition-colors" />
                <input
                  id="token"
                  name="token"
                  type="text"
                  placeholder="Paste reset token"
                  required
                  value={resetForm.token}
                  onChange={handleResetChange}
                  className="input pl-9 py-2.5 text-sm bg-dark-bg/50 focus:bg-dark-bg transition-colors focus:border-secondary/50 focus:ring-secondary/50"
                />
              </div>

              <div className="relative group">
                <Lock className="absolute left-3 top-3 h-4 w-4 text-dark-muted group-focus-within:text-secondary transition-colors" />
                <input
                  id="new-password"
                  name="password"
                  type="password"
                  placeholder="New password"
                  required
                  value={resetForm.password}
                  onChange={handleResetChange}
                  className="input pl-9 py-2.5 text-sm bg-dark-bg/50 focus:bg-dark-bg transition-colors focus:border-secondary/50 focus:ring-secondary/50"
                />
              </div>

              <div className="relative group">
                <Lock className="absolute left-3 top-3 h-4 w-4 text-dark-muted group-focus-within:text-secondary transition-colors" />
                <input
                  id="confirm-new-password"
                  name="confirmPassword"
                  type="password"
                  placeholder="Confirm new password"
                  required
                  value={resetForm.confirmPassword}
                  onChange={handleResetChange}
                  className="input pl-9 py-2.5 text-sm bg-dark-bg/50 focus:bg-dark-bg transition-colors focus:border-secondary/50 focus:ring-secondary/50"
                />
              </div>

              <button className="w-full btn bg-secondary/10 text-secondary border border-secondary/50 hover:bg-secondary/20 hover:shadow-glow-secondary py-2.5 text-sm font-semibold" type="submit" disabled={resetLoading}>
                {resetLoading ? "Updating..." : "Update Password"}
              </button>
            </form>
          </div>
        </div>

        <div className="mt-8 pt-6 border-t border-dark-border text-center">
          <p className="text-sm text-dark-muted">
            Remembered your password?{" "}
            <Link to="/login" className="text-primary hover:text-primary-light font-medium transition-colors">
              Back to sign in
            </Link>
          </p>
        </div>
      </section>
    </div>
  );
};

export default ForgotPassword;
