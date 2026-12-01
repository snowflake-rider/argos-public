import { useEffect, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import { loadGoogle } from "@/lib/google"

type Props = {
  clientId: string
  nonce: string
  onCredential: (credential: string) => void
}

export function GoogleSignIn({ clientId, nonce, onCredential }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const [error, setError] = useState("")
  const [ready, setReady] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let active = true
    let observer: ResizeObserver | undefined
    const element = container.current
    if (!element) return

    loadGoogle().then((google) => {
      if (!active) return
      google.accounts.id.initialize({
        client_id: clientId,
        nonce,
        auto_select: false,
        use_fedcm_for_button: true,
        button_auto_select: false,
        ux_mode: "popup",
        callback: ({ credential }) => {
          if (active) onCredential(credential)
        },
      })
      let lastWidth = 0
      const render = () => {
        const width = Math.min(400, Math.floor(element.getBoundingClientRect().width))
        if (width === lastWidth || width < 1) return
        lastWidth = width
        element.replaceChildren()
        google.accounts.id.renderButton(element, {
          type: "standard",
          theme: "outline",
          size: "large",
          text: "continue_with",
          shape: "rectangular",
          width,
        })
      }
      render()
      observer = new ResizeObserver(render)
      observer.observe(element)
      setReady(true)
    }).catch((reason: Error) => {
      if (active) setError(reason.message)
    })

    return () => {
      active = false
      observer?.disconnect()
      element.replaceChildren()
    }
  }, [clientId, nonce, onCredential, attempt])

  return (
    <div className="flex flex-col gap-3">
      {!ready && !error && <Button size="welcome" disabled>Loading Google…</Button>}
      <div ref={container} className="google-button" />
      {error && (
        <>
          <p className="auth-message" role="alert">{error}</p>
          <Button size="welcome" onClick={() => {
            setError("")
            setReady(false)
            setAttempt((value) => value + 1)
          }}>Try again</Button>
        </>
      )}
    </div>
  )
}
