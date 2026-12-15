import React, { useState, useEffect } from "react";
import { useNavigate, useLocation, Link } from "react-router-dom";
import {
    Shield,
    Key,
    Send,
    Lock,
    AlertCircle,
    CheckCircle2,
    Loader2,
    ArrowLeft
} from "lucide-react";
import { Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { buildApiUrl } from "../utils/env";

const AdminLogin = () => {
    const navigate = useNavigate();
    const location = useLocation();
    const [otp, setOtp] = useState("");
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState("");
    const [message, setMessage] = useState("");
    const [step, setStep] = useState(1); // 1: Request, 2: Verify

    // Clear verification state on mount
    useEffect(() => {
        // Optional: any cleanup
    }, []);

    const safeParse = async (response) => {
        const text = await response.text();
        if (!text) return {};
        try {
            return JSON.parse(text);
        } catch (err) {
            return { parseError: true, raw: text };
        }
    };

    const handleRequestAccess = async () => {
        setIsLoading(true);
        setError("");
        setMessage("");

        try {
            const response = await fetch(buildApiUrl("/api/admin/request-access"), {
                method: "POST",
                credentials: "include",
            });

            const data = await safeParse(response);

            if (!response.ok) {
                throw new Error(data.detail || data.message || data.error || (data.parseError ? "Server returned non-JSON response" : "Failed to request access code"));
            }

            setMessage("Access code sent to your Telegram!");
            setStep(2);
        } catch (err) {
            console.error(err);
            setError(err.message || "Failed to connect to server");
        } finally {
            setIsLoading(false);
        }
    };

    const handleVerify = async (e) => {
        e.preventDefault();
        setIsLoading(true);
        setError("");

        try {
            const response = await fetch(buildApiUrl("/api/admin/login"), {
                method: "POST",
                credentials: "include",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ otp }),
            });

            const data = await safeParse(response);

            if (!response.ok) {
                throw new Error(data.detail || data.message || data.error || (data.parseError ? "Server returned non-JSON response" : "Invalid access code"));
            }

            // Navigate to admin dashboard
            const from = location.state?.from?.pathname || "/admin";
            navigate(from, { replace: true });

        } catch (err) {
            console.error(err);
            setError(err.message);
        } finally {
            setIsLoading(false);
        }
    };

    return (
        <div className="min-h-screen bg-dark-bg flex items-center justify-center p-4 relative">

            {/* Back Button in Top Left */}
            <div className="absolute top-6 left-6">
                <Link
                    to="/login"
                    className="flex items-center gap-2 text-sm font-medium text-dark-muted hover:text-white transition-colors duration-300"
                >
                    <ArrowLeft className="w-4 h-4" />
                    <span>Back to Login</span>
                </Link>
            </div>

            <div className="w-full max-w-md space-y-8 animate-in fade-in zoom-in duration-300">

                {/* Header Logo */}
                <div className="flex flex-col items-center justify-center space-y-2">
                    <div className="p-3 bg-red-500/10 rounded-full ring-1 ring-red-500/20">
                        <Shield className="w-8 h-8 text-red-500" />
                    </div>
                    <h1 className="text-2xl font-bold text-white tracking-tight">Admin Portal</h1>
                    <p className="text-dark-muted text-sm">Secure Access Verification</p>
                </div>

                <Card className="p-6">
                    <div className="text-center mb-6">
                        <h2 className="text-xl font-bold text-white">
                            {step === 1 ? "Authentication Required" : "Enter Access Code"}
                        </h2>
                    </div>

                    <div>
                        {error && (
                            <div className="mb-4 p-3 bg-red-500/10 border border-red-500/20 rounded-lg flex items-center gap-2 text-red-400 text-sm">
                                <AlertCircle className="w-4 h-4 shrink-0" />
                                {error}
                            </div>
                        )}

                        {message && (
                            <div className="mb-4 p-3 bg-green-500/10 border border-green-500/20 rounded-lg flex items-center gap-2 text-green-400 text-sm">
                                <CheckCircle2 className="w-4 h-4 shrink-0" />
                                {message}
                            </div>
                        )}

                        {step === 1 ? (
                            <div className="space-y-4 text-center">
                                <div className="p-6 border-2 border-dashed border-dark-border rounded-xl bg-dark-bg/50">
                                    <Lock className="w-12 h-12 text-dark-muted mx-auto mb-3" />
                                    <p className="text-dark-muted text-sm">
                                        To access the admin dashboard, you must request a temporary access code.
                                        The code will be sent to the configured Telegram account.
                                    </p>
                                </div>

                                <Button
                                    className="w-full"
                                    size="lg"
                                    onClick={handleRequestAccess}
                                    disabled={isLoading}
                                >
                                    {isLoading ? (
                                        <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                                    ) : (
                                        <Send className="w-4 h-4 mr-2" />
                                    )}
                                    {isLoading ? "Sending..." : "Request Access Code"}
                                </Button>
                            </div>
                        ) : (
                            <form onSubmit={handleVerify} className="space-y-6">
                                <div className="space-y-2">
                                    <label htmlFor="otp" className="block text-sm font-medium text-dark-muted">Access Code</label>
                                    <div className="relative">
                                        <Key className="absolute left-3 top-3 h-5 w-5 text-dark-muted" />
                                        <input
                                            id="otp"
                                            type="text"
                                            placeholder="Enter 6-digit code"
                                            className="w-full bg-dark-bg border border-dark-border rounded-lg pl-10 pr-4 py-2.5 text-white placeholder-dark-muted focus:outline-none focus:border-red-500/50 focus:ring-1 focus:ring-red-500/20 text-center tracking-widest text-lg font-mono transition-all"
                                            value={otp}
                                            onChange={(e) => setOtp(e.target.value.replace(/\D/g, '').slice(0, 6))}
                                            maxLength={6}
                                            autoFocus
                                        />
                                    </div>
                                </div>

                                <div className="space-y-3">
                                    <Button
                                        type="submit"
                                        variant="danger"
                                        className="w-full"
                                        size="lg"
                                        disabled={isLoading || otp.length < 6}
                                    >
                                        {isLoading ? (
                                            <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                                        ) : (
                                            "Verify & Login"
                                        )}
                                    </Button>

                                    <button
                                        type="button"
                                        onClick={() => { setStep(1); setOtp(""); setError(""); }}
                                        className="w-full text-xs text-dark-muted hover:text-white transition-colors"
                                    >
                                        Start Over
                                    </button>
                                </div>
                            </form>
                        )}
                    </div>
                    <div className="mt-8 pt-4 border-t border-dark-border text-center">
                        <p className="text-[10px] text-dark-muted uppercase tracking-wider">
                            Authorized Personnel Only • IP Logged
                        </p>
                    </div>
                </Card>
            </div>
        </div>
    );
};

export default AdminLogin;
