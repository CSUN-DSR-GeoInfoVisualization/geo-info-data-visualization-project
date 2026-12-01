import { useState, useRef, type FormEvent } from "react";
import { Envelope, Lock, Eye, EyeSlash, Fire, MapPin, ArrowRight, CircleNotch, CheckCircle, BellRinging } from "@phosphor-icons/react";
import { FireScopeBrandMark } from "./firescope-brand";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Label } from "./ui/label";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "./ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./ui/tabs";

const API_URL = import.meta.env.VITE_API_URL as string;

interface AuthPageProps {
  onAuthSuccess?: () => void;
}

type FieldErrors = Record<string, string>;

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const NETWORK_MSG = "We can't reach FireScope right now. Check your internet connection and try again, or continue as a guest.";

// Turns an HTTP failure into a message that says what happened and what to do next.
function serverMessage(status: number, serverText: string | undefined, fallback: string) {
  if (status === 401) return "That email and password don't match. Check both and try again.";
  if (status === 409) return "An account with this email already exists. Sign in instead.";
  if (status === 429) return "Too many attempts. Wait a few minutes, then try again.";
  if (status >= 500) return "FireScope's server had a problem. Try again in a minute, or continue as a guest.";
  return serverText || fallback;
}

// This build ships a precompiled Tailwind stylesheet with no JIT, so any utility not already in
// index.css (media queries, hover, focus-visible, most colors) is silently dropped. These scoped
// rules cover what this page needs; everything is prefixed with .fs-auth.
const STYLES = `
.fs-auth { min-height: 100vh; min-height: 100dvh; display: flex; background: #faf9f7; color: #1c1917; }
.fs-auth :focus-visible { outline: 2px solid #1c1917; outline-offset: 2px; }
.fs-auth input:not([type=checkbox]) { background: #fff; border-color: #78716c; height: 44px; }
.fs-auth input[aria-invalid=true] { border-color: #b91c1c; }
.fs-auth [role=tablist] { height: auto; padding: 4px; background: #efedea; }
.fs-auth [role=tab] { min-height: 44px; color: #57534e; }
.fs-auth [role=tab][data-state=active] { background: #fff; color: #1c1917; box-shadow: 0 1px 2px rgba(28,25,23,.12); }
.fs-auth-aside { display: none; }
.fs-auth-main { flex: 1; display: flex; flex-direction: column; padding: 24px 16px; min-width: 0; }
.fs-auth-inner { width: 100%; max-width: 420px; margin: auto; }
.fs-auth-mobile-brand { margin-bottom: 20px; }
.fs-auth-primary { width: 100%; min-height: 44px; background: #b91c1c; color: #fff; border: 0; }
.fs-auth-primary:hover:not(:disabled) { background: #991b1b; color: #fff; }
.fs-auth-primary:disabled { opacity: .75; cursor: progress; }
.fs-auth-secondary { width: 100%; min-height: 44px; background: #fff; color: #1c1917; border: 1px solid #a8a29e; }
.fs-auth-secondary:hover { background: #f5f5f4; }
.fs-auth-link { min-height: 44px; padding: 0 4px; color: #b91c1c; font-weight: 500; background: none; border: 0; cursor: pointer; text-decoration: underline; text-underline-offset: 3px; }
.fs-auth-link:hover { color: #7f1d1d; }
.fs-auth-eye { position: absolute; right: 0; top: 0; width: 44px; height: 44px; display: flex; align-items: center; justify-content: center; color: #57534e; background: none; border: 0; cursor: pointer; border-radius: 6px; }
.fs-auth-eye:hover { color: #1c1917; }
.fs-auth-field-icon { position: absolute; left: 12px; top: 14px; width: 16px; height: 16px; color: #78716c; pointer-events: none; }
.fs-auth-spin { animation: fs-auth-spin .8s linear infinite; }
@keyframes fs-auth-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .fs-auth-spin { animation: none; } }
@media (min-width: 1024px) {
  .fs-auth-aside { display: flex; flex-direction: column; justify-content: center; width: 44%; max-width: 560px; padding: 48px; background: #fff; border-right: 1px solid #e7e5e4; }
  .fs-auth-mobile-brand { display: none; }
  .fs-auth-main { padding: 48px 32px; }
}
`;

const FEATURES = [
  { icon: Fire, title: "Daily wildfire risk", desc: "The chance that a fire larger than 1,000 acres starts, updated every day." },
  { icon: MapPin, title: "Risk where you are", desc: "By county, ZIP code, census tract, and neighborhood across California." },
  { icon: BellRinging, title: "Alerts with an account", desc: "Save your locations and choose when FireScope should notify you." },
];

const PURPOSE = "FireScope shows the daily chance of a large wildfire starting anywhere in California.";

function FieldError({ id, message }: { id: string; message?: string }) {
  return (
    <p id={id} aria-live="polite" className="text-sm" style={{ color: "#b91c1c", margin: 0, minHeight: message ? undefined : 0 }}>
      {message}
    </p>
  );
}

// One wrapper so empty live regions add no gap above the submit button.
function FormMessages({ error, status }: { error: string | null; status: string | null }) {
  return (
    <div className="w-full">
      <div role="alert">
        {error && (
          <p className="text-sm" style={{ margin: "0 0 12px", padding: "10px 12px", borderRadius: 8, background: "#fef2f2", border: "1px solid #fca5a5", color: "#991b1b" }}>
            {error}
          </p>
        )}
      </div>
      <div role="status">
        {status && (
          <p className="text-sm flex items-center gap-2" style={{ margin: "0 0 12px", padding: "10px 12px", borderRadius: 8, background: "#ecfdf5", border: "1px solid #6ee7b7", color: "#065f46" }}>
            <CheckCircle className="h-4 w-4 shrink-0" aria-hidden />
            {status}
          </p>
        )}
      </div>
    </div>
  );
}

export function AuthPage({ onAuthSuccess }: AuthPageProps) {
  const [tab, setTab] = useState("login");
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [showResetHelp, setShowResetHelp] = useState(false);

  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");

  const [signupEmail, setSignupEmail] = useState("");
  const [signupPassword, setSignupPassword] = useState("");
  const [signupConfirmPassword, setSignupConfirmPassword] = useState("");
  const [signupTerms, setSignupTerms] = useState(false);

  const loginFormRef = useRef<HTMLFormElement>(null);
  const signupFormRef = useRef<HTMLFormElement>(null);

  // Shows the errors and moves focus to the first invalid field. Returns true when the form is valid.
  const applyErrors = (errs: FieldErrors, form: HTMLFormElement | null) => {
    setFieldErrors(errs);
    const first = Object.keys(errs)[0];
    if (first) (form?.querySelector(`#${first}`) as HTMLElement | null)?.focus();
    return !first;
  };

  // Once a field has an error, clear it as soon as the user edits that field.
  const clearFieldError = (id: string) => {
    if (fieldErrors[id]) setFieldErrors(({ [id]: _, ...rest }) => rest);
  };

  const emailError = (value: string) =>
    !value.trim() ? "Enter your email address." : !EMAIL_RE.test(value.trim()) ? "Enter an email like name@example.com." : undefined;

  const handleLogin = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    const errs: FieldErrors = {};
    const em = emailError(loginEmail);
    if (em) errs["login-email"] = em;
    if (!loginPassword) errs["login-password"] = "Enter your password.";
    if (!applyErrors(errs, loginFormRef.current)) return;

    setIsLoading(true);

    try {
      const res = await fetch(`${API_URL}/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: loginEmail, password: loginPassword }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(serverMessage(res.status, data.error, "Sign-in didn't work. Check your email and password, then try again."));
        return;
      }
      localStorage.setItem("token", data.token);
      setSuccess("Signed in. Opening FireScope...");
      setTimeout(() => onAuthSuccess?.(), 600);
    } catch {
      setError(NETWORK_MSG);
    } finally {
      setIsLoading(false);
    }
  };

  const handleSignup = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    const errs: FieldErrors = {};
    const em = emailError(signupEmail);
    if (em) errs["signup-email"] = em;
    if (signupPassword.length < 8) errs["signup-password"] = "Use at least 8 characters.";
    if (signupPassword !== signupConfirmPassword) errs["signup-confirm-password"] = "Passwords don't match. Type the same password in both fields.";
    if (!signupTerms) errs["signup-terms"] = "Check this box to create an account.";
    if (!applyErrors(errs, signupFormRef.current)) return;

    setIsLoading(true);

    try {
      const res = await fetch(`${API_URL}/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: signupEmail, password: signupPassword }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(serverMessage(res.status, data.error, "We couldn't create your account. Check your details and try again."));
        return;
      }
      const loginRes = await fetch(`${API_URL}/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: signupEmail, password: signupPassword }),
      });
      const loginData = await loginRes.json().catch(() => ({}));
      if (!loginRes.ok) {
        // Account exists now; send them to Sign In with the email filled in.
        setLoginEmail(signupEmail);
        setTab("login");
        setSuccess("Account created. Sign in with your new password.");
        return;
      }
      localStorage.setItem("token", loginData.token);
      setSuccess("Account created. Opening FireScope...");
      setTimeout(() => onAuthSuccess?.(), 600);
    } catch {
      setError(NETWORK_MSG);
    } finally {
      setIsLoading(false);
    }
  };

  const passwordStrength = signupPassword.length === 0
    ? 0
    : signupPassword.length < 8
      ? 1
      : /(?=.*[A-Z])(?=.*[0-9])/.test(signupPassword)
        ? 3
        : 2;

  const strengthLabel = ["", "Weak", "Fair", "Strong"][passwordStrength];
  const strengthColor = ["", "#dc2626", "#ca8a04", "#059669"][passwordStrength];

  const describedBy = (id: string, extra?: string) => [fieldErrors[id] ? `${id}-error` : "", extra ?? ""].filter(Boolean).join(" ") || undefined;

  const passwordToggle = (controls: string) => (
    <button
      type="button"
      onClick={() => setShowPassword(!showPassword)}
      className="fs-auth-eye"
      aria-label={showPassword ? "Hide password" : "Show password"}
      aria-pressed={showPassword}
      aria-controls={controls}
    >
      {showPassword ? <EyeSlash className="h-4 w-4" aria-hidden /> : <Eye className="h-4 w-4" aria-hidden />}
    </button>
  );

  const brand = (
    <div>
      <h1 style={{ margin: 0 }}>
        <FireScopeBrandMark height={40} variant="plain" />
      </h1>
      <p className="text-sm" style={{ color: "#44403c", marginTop: 10, lineHeight: 1.5 }}>
        <Fire className="h-4 w-4 inline-block" style={{ color: "#c2410c", marginRight: 6, verticalAlign: "-2px" }} aria-hidden />
        {PURPOSE}
      </p>
    </div>
  );

  return (
    <div className="fs-auth">
      <style>{STYLES}</style>

      {/* Left panel: what FireScope is (desktop only) */}
      <aside className="fs-auth-aside" aria-label="About FireScope">
        <div>
          <FireScopeBrandMark height={48} variant="plain" />
        </div>
        <h1 className="font-bold" style={{ fontSize: 30, lineHeight: 1.2, margin: "32px 0 12px", color: "#1c1917" }}>
          California wildfire risk, every day
        </h1>
        <p style={{ fontSize: 16, lineHeight: 1.6, color: "#44403c", margin: "0 0 32px", maxWidth: "60ch" }}>
          {PURPOSE} Anyone can view the maps. An account lets you save places and get alerts for them.
        </p>
        <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: 20 }}>
          {FEATURES.map(({ icon: Icon, title, desc }) => (
            <li key={title} className="flex items-start gap-3">
              <span className="shrink-0 flex items-center justify-center" style={{ width: 32, height: 32, borderRadius: 8, background: "#fff7ed", border: "1px solid #fed7aa" }}>
                <Icon className="h-4 w-4" style={{ color: "#c2410c" }} aria-hidden />
              </span>
              <span>
                <span className="block text-sm font-medium" style={{ color: "#1c1917" }}>{title}</span>
                <span className="block text-sm" style={{ color: "#57534e" }}>{desc}</span>
              </span>
            </li>
          ))}
        </ul>
      </aside>

      {/* Right panel: auth form */}
      <main className="fs-auth-main">
        <div className="fs-auth-inner">
          <div className="fs-auth-mobile-brand">{brand}</div>

          <Card style={{ gap: 0, boxShadow: "0 1px 3px rgba(28,25,23,.08)", borderColor: "#e7e5e4" }}>
            <Tabs
              value={tab}
              className="w-full"
              onValueChange={(v) => { setTab(v); setError(null); setSuccess(null); setFieldErrors({}); }}
            >
              <CardHeader style={{ padding: "16px 16px 12px" }}>
                <TabsList className="grid w-full grid-cols-2">
                  <TabsTrigger value="login" className="text-sm font-medium">Sign in</TabsTrigger>
                  <TabsTrigger value="signup" className="text-sm font-medium">Create account</TabsTrigger>
                </TabsList>
              </CardHeader>

              {/* Login Tab */}
              <TabsContent value="login" className="mt-0" tabIndex={-1}>
                <form ref={loginFormRef} onSubmit={handleLogin} noValidate>
                  <CardContent className="space-y-4" style={{ padding: "4px 16px 0" }}>
                    <div>
                      <CardTitle aria-level={2} role="heading" className="font-bold" style={{ fontSize: 22, color: "#1c1917" }}>Welcome back</CardTitle>
                      <CardDescription className="text-sm" style={{ marginTop: 6, color: "#57534e" }}>
                        Sign in to see alerts for your saved places.
                      </CardDescription>
                    </div>

                    <div className="space-y-2">
                      <Label htmlFor="login-email">Email</Label>
                      <div className="relative">
                        <Envelope className="fs-auth-field-icon" aria-hidden />
                        <Input
                          id="login-email"
                          type="email"
                          inputMode="email"
                          autoComplete="email"
                          autoCapitalize="none"
                          spellCheck={false}
                          placeholder="name@example.com"
                          className="pl-10"
                          value={loginEmail}
                          onChange={(e) => { setLoginEmail(e.target.value); clearFieldError("login-email"); }}
                          aria-invalid={!!fieldErrors["login-email"]}
                          aria-describedby={describedBy("login-email")}
                          required
                        />
                      </div>
                      <FieldError id="login-email-error" message={fieldErrors["login-email"]} />
                    </div>

                    <div className="space-y-2">
                      <Label htmlFor="login-password">Password</Label>
                      <div className="relative">
                        <Lock className="fs-auth-field-icon" aria-hidden />
                        <Input
                          id="login-password"
                          type={showPassword ? "text" : "password"}
                          autoComplete="current-password"
                          className="pl-10"
                          style={{ paddingRight: 48 }}
                          value={loginPassword}
                          onChange={(e) => { setLoginPassword(e.target.value); clearFieldError("login-password"); }}
                          aria-invalid={!!fieldErrors["login-password"]}
                          aria-describedby={describedBy("login-password")}
                          required
                        />
                        {passwordToggle("login-password")}
                      </div>
                      <FieldError id="login-password-error" message={fieldErrors["login-password"]} />
                    </div>

                    <div className="text-sm">
                      <button
                        type="button"
                        className="fs-auth-link"
                        style={{ marginLeft: -4 }}
                        aria-expanded={showResetHelp}
                        aria-controls="reset-help"
                        onClick={() => setShowResetHelp(!showResetHelp)}
                      >
                        Forgot password?
                      </button>
                      {showResetHelp && (
                        <p id="reset-help" className="text-sm" style={{ margin: "4px 0 0", color: "#44403c", lineHeight: 1.5 }}>
                          Password reset isn't available yet. You can create a new account with another email, or continue as a guest.
                        </p>
                      )}
                    </div>
                  </CardContent>

                  <CardFooter className="flex flex-col" style={{ padding: "16px 16px 0" }}>
                    <FormMessages error={error} status={success} />
                    <Button type="submit" className="fs-auth-primary" disabled={isLoading} aria-busy={isLoading}>
                      {isLoading ? (
                        <CircleNotch className="h-4 w-4 fs-auth-spin" aria-hidden />
                      ) : (
                        <ArrowRight className="h-4 w-4" aria-hidden />
                      )}
                      {isLoading ? "Signing in..." : "Sign in"}
                    </Button>
                  </CardFooter>
                </form>
              </TabsContent>

              {/* Signup Tab */}
              <TabsContent value="signup" className="mt-0" tabIndex={-1}>
                <form ref={signupFormRef} onSubmit={handleSignup} noValidate>
                  <CardContent className="space-y-4" style={{ padding: "4px 16px 0" }}>
                    <div>
                      <CardTitle aria-level={2} role="heading" className="font-bold" style={{ fontSize: 22, color: "#1c1917" }}>Create an account</CardTitle>
                      <CardDescription className="text-sm" style={{ marginTop: 6, color: "#57534e" }}>
                        Free. Save your places and get alerts when their risk goes up.
                      </CardDescription>
                    </div>

                    <div className="space-y-2">
                      <Label htmlFor="signup-email">Email</Label>
                      <div className="relative">
                        <Envelope className="fs-auth-field-icon" aria-hidden />
                        <Input
                          id="signup-email"
                          type="email"
                          inputMode="email"
                          autoComplete="email"
                          autoCapitalize="none"
                          spellCheck={false}
                          placeholder="name@example.com"
                          className="pl-10"
                          value={signupEmail}
                          onChange={(e) => { setSignupEmail(e.target.value); clearFieldError("signup-email"); }}
                          aria-invalid={!!fieldErrors["signup-email"]}
                          aria-describedby={describedBy("signup-email")}
                          required
                        />
                      </div>
                      <FieldError id="signup-email-error" message={fieldErrors["signup-email"]} />
                    </div>

                    <div className="space-y-2">
                      <Label htmlFor="signup-password">Password</Label>
                      <div className="relative">
                        <Lock className="fs-auth-field-icon" aria-hidden />
                        <Input
                          id="signup-password"
                          type={showPassword ? "text" : "password"}
                          autoComplete="new-password"
                          className="pl-10"
                          style={{ paddingRight: 48 }}
                          value={signupPassword}
                          onChange={(e) => { setSignupPassword(e.target.value); clearFieldError("signup-password"); }}
                          aria-invalid={!!fieldErrors["signup-password"]}
                          aria-describedby={describedBy("signup-password", "signup-password-hint")}
                          required
                          minLength={8}
                        />
                        {passwordToggle("signup-password")}
                      </div>
                      <div id="signup-password-hint" className="flex items-center gap-2">
                        <span className="text-sm" style={{ color: "#57534e" }}>At least 8 characters.</span>
                        {passwordStrength > 0 && (
                          <>
                            <span className="flex-1 flex gap-1" style={{ minWidth: 48 }} aria-hidden>
                              {[1, 2, 3].map((i) => (
                                <span key={i} className="flex-1 rounded-full" style={{ height: 4, background: i <= passwordStrength ? strengthColor : "#e7e5e4" }} />
                              ))}
                            </span>
                            <span className="text-sm" style={{ color: "#44403c" }}>Strength: {strengthLabel}</span>
                          </>
                        )}
                      </div>
                      <FieldError id="signup-password-error" message={fieldErrors["signup-password"]} />
                    </div>

                    <div className="space-y-2">
                      <Label htmlFor="signup-confirm-password">Confirm password</Label>
                      <div className="relative">
                        <Lock className="fs-auth-field-icon" aria-hidden />
                        <Input
                          id="signup-confirm-password"
                          type={showPassword ? "text" : "password"}
                          autoComplete="new-password"
                          className="pl-10"
                          style={{ paddingRight: 40 }}
                          value={signupConfirmPassword}
                          onChange={(e) => { setSignupConfirmPassword(e.target.value); clearFieldError("signup-confirm-password"); }}
                          aria-invalid={!!fieldErrors["signup-confirm-password"]}
                          aria-describedby={describedBy("signup-confirm-password")}
                          required
                          minLength={8}
                        />
                        {signupConfirmPassword.length > 0 && signupPassword === signupConfirmPassword && (
                          <CheckCircle className="h-4 w-4" style={{ position: "absolute", right: 14, top: 14, color: "#059669" }} aria-label="Passwords match" />
                        )}
                      </div>
                      <FieldError id="signup-confirm-password-error" message={fieldErrors["signup-confirm-password"]} />
                    </div>

                    <div>
                      <label htmlFor="signup-terms" className="flex items-center gap-3 text-sm" style={{ minHeight: 44, color: "#44403c", cursor: "pointer" }}>
                        <input
                          id="signup-terms"
                          type="checkbox"
                          checked={signupTerms}
                          onChange={(e) => { setSignupTerms(e.target.checked); clearFieldError("signup-terms"); }}
                          aria-invalid={!!fieldErrors["signup-terms"]}
                          aria-describedby={describedBy("signup-terms")}
                          style={{ width: 20, height: 20, accentColor: "#b91c1c", flexShrink: 0 }}
                        />
                        I agree to the Terms of Service and Privacy Policy
                      </label>
                      <FieldError id="signup-terms-error" message={fieldErrors["signup-terms"]} />
                    </div>
                  </CardContent>

                  <CardFooter className="flex flex-col" style={{ padding: "16px 16px 0" }}>
                    <FormMessages error={error} status={success} />
                    <Button type="submit" className="fs-auth-primary" disabled={isLoading} aria-busy={isLoading}>
                      {isLoading ? (
                        <CircleNotch className="h-4 w-4 fs-auth-spin" aria-hidden />
                      ) : (
                        <ArrowRight className="h-4 w-4" aria-hidden />
                      )}
                      {isLoading ? "Creating account..." : "Create account"}
                    </Button>
                  </CardFooter>
                </form>
              </TabsContent>
            </Tabs>

            {/* Guest access: shared by both tabs, right under the submit button */}
            <div style={{ padding: "12px 16px 16px" }}>
              <div className="flex items-center gap-3 text-sm" style={{ color: "#57534e", margin: "4px 0 12px" }} aria-hidden>
                <span className="flex-1" style={{ height: 1, background: "#e7e5e4" }} />
                or
                <span className="flex-1" style={{ height: 1, background: "#e7e5e4" }} />
              </div>
              <Button
                type="button"
                variant="outline"
                onClick={() => onAuthSuccess?.()}
                className="fs-auth-secondary"
                aria-describedby="guest-hint"
              >
                Continue as guest
                <ArrowRight className="h-4 w-4" aria-hidden />
              </Button>
              <p id="guest-hint" className="text-sm text-center" style={{ color: "#57534e", margin: "8px 0 0" }}>
                View maps, risk, shelters, and news. No account needed.
              </p>
            </div>
          </Card>

          <p className="text-center text-xs" style={{ color: "#57534e", marginTop: 20, lineHeight: 1.6 }}>
            Wildfire Prediction Senior Research Project, California State University, Northridge
            <br />
            Ido Cohen, Alex Hernandez-Abrego, Sannia Jean, Ivan Lopez, Tony Song
          </p>
        </div>
      </main>
    </div>
  );
}
