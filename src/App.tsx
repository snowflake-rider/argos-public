import { lazy, Suspense, useCallback, useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { GoogleSignIn } from "@/components/google-sign-in"
import { readSession, signIn, signOut, type AuthSession } from "@/lib/auth"

const RoutePlanner = lazy(() => import("@/components/route-planner"))

export default function App() {
  const [session, setSession] = useState<AuthSession | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    readSession()
      .then((result) => {
        if (active) setSession(result)
      })
      .catch(() => {
        if (active) setError("Could not load sign-in. Please try again.")
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  const handleCredential = useCallback(async (credential: string) => {
    setBusy("Signing in…")
    setError("")
    try {
      const user = await signIn(credential)
      setSession((current) => current && { ...current, user, nonce: null })
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not sign in. Please try again."
      )
    } finally {
      setBusy("")
    }
  }, [])

  async function reloadSession() {
    setLoading(true)
    setError("")
    try {
      setSession(await readSession())
    } catch {
      setError("Could not load sign-in. Please try again.")
    } finally {
      setLoading(false)
    }
  }

  async function handleSignOut() {
    setBusy("Signing out…")
    setError("")
    try {
      await signOut()
      setSession(null)
      setSession(await readSession())
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not sign out. Please try again."
      )
    } finally {
      setBusy("")
    }
  }

  if (session?.user)
    return (
      <Suspense
        fallback={
          <main className="planner-loading" role="status">
            Opening your route planner…
          </main>
        }
      >
        <RoutePlanner
          user={session.user}
          onSignOut={handleSignOut}
          busy={Boolean(busy)}
          authError={error}
        />
      </Suspense>
    )

  return (
    <main className="welcome" aria-labelledby="welcome-title">
      <img
        className="welcome-art"
        src="/argos-globe.png"
        alt=""
        fetchPriority="high"
      />
      <div className="welcome-shade" aria-hidden="true" />

      <div className="welcome-content">
        <header className="welcome-copy">
          <p className="welcome-eyebrow">
            <span className="size-1.5 bg-foreground" aria-hidden="true" />
            Welcome to Argos
          </p>
          <h1 id="welcome-title">Argos</h1>
          <p className="welcome-tagline">Smart Riding Experience</p>
        </header>

        <div
          className="welcome-action flex flex-col gap-4"
          aria-busy={loading || Boolean(busy)}
        >
          {loading || busy ? (
            <Button size="welcome" className="w-full" disabled>
              {busy || "Loading…"}
            </Button>
          ) : session?.clientId && session.nonce ? (
            <GoogleSignIn
              clientId={session.clientId}
              nonce={session.nonce}
              onCredential={handleCredential}
            />
          ) : !session ? (
            <Button size="welcome" className="w-full" onClick={reloadSession}>
              Try again
            </Button>
          ) : (
            <>
              <Button size="welcome" className="w-full" disabled>
                <span data-icon="inline-start" aria-hidden="true">
                  G
                </span>
                Continue with Google
              </Button>
              <p className="auth-message" role="status">
                Google sign-in is being set up.
              </p>
            </>
          )}

          {error && (
            <p className="auth-message" role="alert">
              {error}
            </p>
          )}
        </div>
      </div>
    </main>
  )
}
