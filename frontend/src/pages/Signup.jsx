import { useEffect, useState, useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { buildApiUrl } from "../utils/env";
import { AlertTriangle, CheckCircle, User, Lock, FileText, Check, X } from "lucide-react";

// Password strength calculator
const getPasswordStrength = (password) => {
  if (!password) return { score: 0, label: '', color: '' }
  
  let score = 0
  const checks = {
    length: password.length >= 8,
    uppercase: /[A-Z]/.test(password),
    lowercase: /[a-z]/.test(password),
    number: /[0-9]/.test(password),
    special: /[!@#$%^&*(),.?":{}|<>]/.test(password)
  }
  
  score = Object.values(checks).filter(Boolean).length
  
  if (score <= 2) return { score, label: 'Weak', color: 'bg-loss', textColor: 'text-loss', checks }
  if (score <= 3) return { score, label: 'Fair', color: 'bg-warning', textColor: 'text-warning', checks }
  if (score <= 4) return { score, label: 'Good', color: 'bg-primary', textColor: 'text-primary', checks }
  return { score, label: 'Strong', color: 'bg-profit', textColor: 'text-profit', checks }
}

const Signup = () => {
  const navigate = useNavigate();

  useEffect(() => {
    // Clean up body class if it was added by legacy code
    document.body.classList.remove("auth-body");
  }, []);

  const [formData, setFormData] = useState({
    fullName: "",
    username: "",
    password: "",
    confirmPassword: "",
    acceptTerms: false,
  });
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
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
    setSuccess("");

    if (formData.password !== formData.confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    if (!formData.acceptTerms) {
      setError("Please accept the Terms & Privacy Policy.");
      return;
    }

    setIsSubmitting(true);
    try {
      const response = await fetch(buildApiUrl("/api/auth/signup"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          full_name: formData.fullName.trim(),
          username: formData.username.trim(),
          password: formData.password,
        }),
      });

      const payload = await response.json().catch(() => ({}));
      const hasSuccessKey = Object.prototype.hasOwnProperty.call(payload, "success");
      const successFlag = hasSuccessKey ? Boolean(payload.success) : response.ok;

      if (!response.ok || successFlag === false) {
        const detail = payload && (payload.detail || payload.error);
        throw new Error(detail || "Unable to create account. Please try again.");
      }

      setSuccess("Account created! We'll reach out with onboarding details shortly.");
      setFormData((prev) => ({
        ...prev,
        password: "",
        confirmPassword: "",
      }));

      // Direct user to login view after short pause
      setTimeout(() => navigate("/login"), 1200);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Unable to create account. Please try again.";
      setError(message);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      {/* Background Elements */}
      <div className="absolute top-0 left-0 w-full h-full overflow-hidden pointer-events-none z-0">
        <div className="absolute top-[-20%] right-[-20%] w-[60%] h-[60%] bg-primary/10 rounded-full blur-[120px] animate-pulse-slow" />
        <div className="absolute bottom-[-20%] left-[-20%] w-[60%] h-[60%] bg-secondary/10 rounded-full blur-[120px] animate-pulse-slow delay-1000" />
      </div>

      <section className="auth-shell animate-fade-in" aria-labelledby="signup-heading">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center mb-4 animate-float">
            <img src="/QA_Logo_PNG.png" alt="QuantAlgo logo" className="h-20 w-auto drop-shadow-[0_0_15px_rgba(45,212,191,0.5)]" />
          </div>
          <h1 id="signup-heading" className="text-2xl font-bold tracking-tight mb-1 drop-shadow-[0_0_15px_rgba(139,92,246,0.5)]">
            <span className="text-white mr-2">JOIN</span>
            <span className="text-transparent bg-clip-text bg-gradient-to-r from-cyan-400 to-blue-500">QUANT</span>
            <span className="text-transparent bg-clip-text bg-gradient-to-r from-violet-500 to-fuchsia-500">ALGO</span>
          </h1>
          <p className="text-[10px] font-medium tracking-[0.3em] text-dark-muted uppercase">Strategy • Signals • Execution</p>
        </div>

        {error && (
          <div className="mb-6 p-4 rounded-xl bg-loss/10 border border-loss/20 flex items-start gap-3 animate-slide-up">
            <AlertTriangle className="w-5 h-5 text-loss shrink-0 mt-0.5" />
            <p className="text-sm text-loss/90">{error}</p>
          </div>
        )}

        {success && (
          <div className="mb-6 p-4 rounded-xl bg-profit/10 border border-profit/20 flex items-start gap-3 animate-slide-up">
            <CheckCircle className="w-5 h-5 text-profit shrink-0 mt-0.5" />
            <p className="text-sm text-profit/90">{success}</p>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="fullName" className="text-xs font-medium text-dark-muted ml-1">Full Name</label>
            <div className="relative group">
              <User className="absolute left-3 top-3.5 h-5 w-5 text-dark-muted group-focus-within:text-secondary transition-colors" />
              <input
                id="fullName"
                name="fullName"
                type="text"
                placeholder="Jane Doe"
                required
                value={formData.fullName}
                onChange={handleChange}
                className="input pl-10 bg-dark-bg/50 focus:bg-dark-bg transition-colors focus:border-secondary/50 focus:ring-secondary/50"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <label htmlFor="signup-username" className="text-xs font-medium text-dark-muted ml-1">Username</label>
            <div className="relative group">
              <User className="absolute left-3 top-3.5 h-5 w-5 text-dark-muted group-focus-within:text-secondary transition-colors" />
              <input
                id="signup-username"
                name="username"
                type="text"
                placeholder="yourusername"
                required
                autoComplete="username"
                value={formData.username}
                onChange={handleChange}
                className="input pl-10 bg-dark-bg/50 focus:bg-dark-bg transition-colors focus:border-secondary/50 focus:ring-secondary/50"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <label htmlFor="signup-password" className="text-xs font-medium text-dark-muted ml-1">Password</label>
              <div className="relative group">
                <Lock className="absolute left-3 top-3.5 h-5 w-5 text-dark-muted group-focus-within:text-secondary transition-colors" />
                <input
                  id="signup-password"
                  name="password"
                  type="password"
                  placeholder="••••••••"
                  required
                  minLength={8}
                  autoComplete="new-password"
                  value={formData.password}
                  onChange={handleChange}
                  className="input pl-10 bg-dark-bg/50 focus:bg-dark-bg transition-colors focus:border-secondary/50 focus:ring-secondary/50"
                  aria-describedby="password-strength"
                />
              </div>
              {/* Password Strength Indicator */}
              {formData.password && (
                <div id="password-strength" className="space-y-2 mt-2">
                  <div className="flex items-center gap-2">
                    <div className="flex-1 h-1.5 bg-dark-bg rounded-full overflow-hidden">
                      <div 
                        className={`h-full transition-all duration-300 ${getPasswordStrength(formData.password).color}`}
                        style={{ width: `${(getPasswordStrength(formData.password).score / 5) * 100}%` }}
                      />
                    </div>
                    <span className={`text-xs font-medium ${getPasswordStrength(formData.password).textColor}`}>
                      {getPasswordStrength(formData.password).label}
                    </span>
                  </div>
                  <div className="grid grid-cols-2 gap-1 text-[10px]">
                    {[
                      { key: 'length', label: '8+ characters' },
                      { key: 'uppercase', label: 'Uppercase' },
                      { key: 'lowercase', label: 'Lowercase' },
                      { key: 'number', label: 'Number' },
                    ].map(({ key, label }) => (
                      <div key={key} className="flex items-center gap-1">
                        {getPasswordStrength(formData.password).checks?.[key] 
                          ? <Check className="w-3 h-3 text-profit" />
                          : <X className="w-3 h-3 text-dark-muted" />
                        }
                        <span className={getPasswordStrength(formData.password).checks?.[key] ? 'text-profit' : 'text-dark-muted'}>
                          {label}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="space-y-1.5">
              <label htmlFor="confirmPassword" className="text-xs font-medium text-dark-muted ml-1">Confirm</label>
              <div className="relative group">
                <Lock className="absolute left-3 top-3.5 h-5 w-5 text-dark-muted group-focus-within:text-secondary transition-colors" />
                <input
                  id="confirmPassword"
                  name="confirmPassword"
                  type="password"
                  placeholder="••••••••"
                  required
                  autoComplete="new-password"
                  value={formData.confirmPassword}
                  onChange={handleChange}
                  className={`input pl-10 bg-dark-bg/50 focus:bg-dark-bg transition-colors focus:border-secondary/50 focus:ring-secondary/50 ${
                    formData.confirmPassword && formData.password !== formData.confirmPassword 
                      ? 'border-loss focus:border-loss' 
                      : ''
                  }`}
                />
              </div>
              {/* Inline password match validation */}
              {formData.confirmPassword && formData.password !== formData.confirmPassword && (
                <p className="text-[10px] text-loss flex items-center gap-1 mt-1">
                  <X className="w-3 h-3" /> Passwords don't match
                </p>
              )}
              {formData.confirmPassword && formData.password === formData.confirmPassword && (
                <p className="text-[10px] text-profit flex items-center gap-1 mt-1">
                  <Check className="w-3 h-3" /> Passwords match
                </p>
              )}
            </div>
          </div>

          <div className="pt-2">
            <label className="flex items-start gap-3 cursor-pointer group p-2 rounded-lg hover:bg-white/5 transition-colors">
              <input
                type="checkbox"
                name="acceptTerms"
                checked={formData.acceptTerms}
                onChange={handleChange}
                className="mt-1 w-4 h-4 rounded border-dark-border bg-dark-bg text-secondary focus:ring-secondary/50 transition-colors"
              />
              <span className="text-xs text-dark-muted group-hover:text-gray-300 transition-colors leading-relaxed">
                I agree to QuantAlgo's <span className="text-secondary hover:underline">Terms of Service</span> and <span className="text-secondary hover:underline">Privacy Policy</span>.
              </span>
            </label>
          </div>

          <button
            className="w-full btn-primary py-3.5 text-base font-semibold shadow-glow-secondary bg-gradient-to-r from-secondary-dark to-secondary hover:shadow-secondary/40 group mt-2"
            type="submit"
            disabled={isSubmitting}
          >
            {isSubmitting ? (
              <>
                <div className="h-5 w-5 rounded-full border-2 border-white/30 border-t-white animate-spin" />
                Creating account...
              </>
            ) : (
              "Create Account"
            )}
          </button>
        </form>

        <div className="mt-8 pt-6 border-t border-dark-border text-center">
          <p className="text-sm text-dark-muted">
            Already have an account?{" "}
            <Link to="/login" className="text-primary hover:text-primary-light font-medium transition-colors">
              Sign in
            </Link>
          </p>
        </div>

        <div className="mt-6 text-center">
          <p className="text-[10px] text-dark-muted/50">
            We'll share onboarding steps with you once the account is approved.
          </p>
        </div>
      </section>
    </div>
  );
};

export default Signup;
