import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { buildApiUrl } from "../utils/env";
import { useAuth, readLastSessionId } from "../contexts/AuthContext";
import { AlertTriangle, CheckCircle, Lock, User, Shield } from "lucide-react";

const Login = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { setAuth, isAuthenticated } = useAuth();

  useEffect(() => {
    if (isAuthenticated) {
      navigate("/welcome", { replace: true });
    }
  }, [isAuthenticated, navigate]);

  const [formData, setFormData] = useState({
    username: "",
    password: "",
    remember: false,
  });
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const handleChange = (event) => {
    const { name, value, type, checked } = event.target;
    setFormData((prev) => ({
      ...prev,
      [name]: type === "checkbox" ? checked : value,
    }));
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError("");
    setIsSubmitting(true);

    try {
      const response = await fetch(buildApiUrl("/api/auth/login"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          username: formData.username.trim(),
          password: formData.password,
          remember: formData.remember,
          previous_session_id: readLastSessionId(),
        }),
      });

      const payload = await response.json().catch(() => ({}));
      const hasSuccessKey = Object.prototype.hasOwnProperty.call(payload, "success");
      const successFlag = hasSuccessKey ? Boolean(payload.success) : response.ok;
      if (!response.ok || successFlag === false) {
        const raw = payload && (payload.detail || payload.error || payload.message);
        let detail = "Unable to sign in.";
        if (typeof raw === "string") {
          detail = raw;
        } else if (raw && typeof raw === "object") {
          detail =
            raw.message ||
            raw.detail ||
            (Array.isArray(raw.details?.errors) && raw.details.errors[0]?.message) ||
            JSON.stringify(raw);
        }
        throw new Error(detail);
      }

      const userPayload = payload.user || null;
      if (userPayload) {
        setAuth(userPayload, formData.remember, payload.session_id || null);
      }

      const redirectTarget = location.state?.from?.pathname || "/welcome";
      navigate(redirectTarget, { replace: true });
    } catch (err) {
      const message = err instanceof Error ? err.message : "Unable to sign in. Please try again.";
      setError(message);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      {/* Admin Link in Top Right */}
      <div className="absolute top-6 right-6 z-20">
        <Link
          to="/admin/login"
          className="flex items-center gap-2 text-sm font-medium text-dark-muted hover:text-primary transition-colors duration-300"
        >
          <Shield className="w-4 h-4" />
          <span>Admin Portal</span>
        </Link>
      </div>

      {/* Background Elements */}
      <div className="absolute top-0 left-0 w-full h-full overflow-hidden pointer-events-none z-0">
        <div className="absolute top-[-20%] left-[-20%] w-[70%] h-[70%] bg-primary/20 rounded-full blur-[120px] animate-pulse-slow mix-blend-screen" />
        <div className="absolute bottom-[-20%] right-[-20%] w-[70%] h-[70%] bg-secondary/20 rounded-full blur-[120px] animate-pulse-slow delay-1000 mix-blend-screen" />
      </div>

      <section className="w-full max-w-md z-10 mx-4 relative" aria-labelledby="login-heading">
        {/* Glass Card Container */}
        <div className="glass-panel p-8 rounded-3xl backdrop-blur-xl bg-dark-card/30 border border-white/5 shadow-2xl relative overflow-hidden">
          {/* Internal Glow Effect */}
          <div className="absolute top-0 right-0 w-64 h-64 bg-primary/10 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2 pointer-events-none opacity-50" />

          <div className="relative z-10">
            <div className="text-center mb-10">
              <div className="inline-flex items-center justify-center mb-6 animate-float">
                <img src="/QA_Logo_PNG.png?v=2" alt="QuantAlgo logo" className="h-24 w-auto drop-shadow-[0_0_25px_rgba(124,58,237,0.6)]" />
              </div>
              <h1 id="login-heading" className="text-3xl font-bold tracking-tight mb-2 drop-shadow-[0_0_15px_rgba(139,92,246,0.5)]">
                <span className="text-transparent bg-clip-text bg-gradient-to-r from-cyan-400 to-blue-500">QUANT</span>
                <span className="text-transparent bg-clip-text bg-gradient-to-r from-violet-500 to-fuchsia-500">ALGO</span>
              </h1>
              <p className="text-[10px] font-bold tracking-[0.4em] text-dark-muted uppercase opacity-80">Strategy • Signals • Execution</p>
            </div>

            {error && (
              <div className="mb-6 p-4 rounded-xl bg-loss/10 border border-loss/20 flex items-start gap-3 animate-slide-up backdrop-blur-sm">
                <AlertTriangle className="w-5 h-5 text-loss shrink-0 mt-0.5" />
                <p className="text-sm text-loss/90 font-medium">{error}</p>
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-6">
              <div className="space-y-2">
                <label htmlFor="username" className="text-xs font-bold text-dark-muted ml-1 uppercase tracking-wide">Username</label>
                <div className="relative group">
                  <div className="absolute inset-0 bg-primary/20 rounded-xl blur opacity-0 group-focus-within:opacity-100 transition-opacity duration-500" />
                  <User className="absolute left-4 top-3.5 h-5 w-5 text-dark-muted group-focus-within:text-primary transition-colors z-10" />
                  <input
                    id="username"
                    name="username"
                    type="text"
                    placeholder="Enter your username"
                    required
                    autoComplete="username"
                    value={formData.username}
                    onChange={handleChange}
                    className="w-full bg-dark-bg/60 border border-white/5 rounded-xl px-4 py-3.5 pl-12 text-sm text-white focus:outline-none focus:border-primary/50 focus:bg-dark-bg/80 placeholder:text-dark-muted/50 transition-all relative z-10"
                  />
                </div>
              </div>

              <div className="space-y-2">
                <label htmlFor="password" className="text-xs font-bold text-dark-muted ml-1 uppercase tracking-wide">Password</label>
                <div className="relative group">
                  <div className="absolute inset-0 bg-primary/20 rounded-xl blur opacity-0 group-focus-within:opacity-100 transition-opacity duration-500" />
                  <Lock className="absolute left-4 top-3.5 h-5 w-5 text-dark-muted group-focus-within:text-primary transition-colors z-10" />
                  <input
                    id="password"
                    name="password"
                    type="password"
                    placeholder="••••••••"
                    required
                    autoComplete="current-password"
                    value={formData.password}
                    onChange={handleChange}
                    className="w-full bg-dark-bg/60 border border-white/5 rounded-xl px-4 py-3.5 pl-12 text-sm text-white focus:outline-none focus:border-primary/50 focus:bg-dark-bg/80 placeholder:text-dark-muted/50 transition-all relative z-10"
                  />
                </div>
              </div>

              <div className="flex items-center justify-between text-sm">
                <label className="flex items-center gap-2 cursor-pointer group">
                  <div className="relative flex items-center">
                    <input
                      type="checkbox"
                      name="remember"
                      checked={formData.remember}
                      onChange={handleChange}
                      className="peer h-4 w-4 cursor-pointer appearance-none rounded border border-dark-border bg-dark-bg checked:border-primary checked:bg-primary transition-all"
                    />
                    <CheckCircle className="absolute pointer-events-none opacity-0 peer-checked:opacity-100 text-white w-3 h-3 left-0.5 top-0.5" />
                  </div>
                  <span className="text-dark-muted group-hover:text-white transition-colors font-medium">Remember me</span>
                </label>
                <Link to="/forgot-password" className="text-primary/80 hover:text-primary transition-colors font-medium hover:underline decoration-primary/30 underline-offset-4">
                  Forgot password?
                </Link>
              </div>

              <button
                className="w-full btn-primary py-4 text-base font-bold shadow-glow-primary hover:shadow-[0_0_30px_rgba(59,130,246,0.5)] transition-all duration-300 group flex items-center justify-center gap-2 uppercase tracking-wide"
                type="submit"
                disabled={isSubmitting}
              >
                {isSubmitting ? (
                  <>
                    <div className="h-5 w-5 rounded-full border-2 border-white/30 border-t-white animate-spin" />
                    <span>Signing in...</span>
                  </>
                ) : (
                  "Sign In"
                )}
              </button>
            </form>

            <div className="mt-8 pt-6 border-t border-white/5 text-center">
              <p className="text-sm text-dark-muted">
                New to QuantAlgo?{" "}
                <Link to="/signup" className="text-secondary hover:text-secondary-light font-bold transition-colors hover:shadow-glow-secondary/20">
                  Create an account
                </Link>
              </p>
            </div>

            <div className="mt-6 text-center opacity-40 hover:opacity-100 transition-opacity">
              <p className="text-[10px] text-white">
                © 2025 QuantAlgo AI • <span className="hover:text-primary cursor-pointer">Privacy</span> • <span className="hover:text-primary cursor-pointer">Terms</span>
              </p>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};

export default Login;
