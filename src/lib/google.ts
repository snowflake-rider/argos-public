type GoogleIdentity = {
  accounts: {
    id: {
      initialize: (options: {
        client_id: string
        nonce: string
        auto_select: boolean
        use_fedcm_for_button: boolean
        button_auto_select: boolean
        ux_mode: "popup"
        callback: (response: { credential: string }) => void
      }) => void
      renderButton: (element: HTMLElement, options: {
        type: "standard"
        theme: "outline"
        size: "large"
        text: "continue_with"
        shape: "rectangular"
        width: number
      }) => void
      disableAutoSelect: () => void
    }
  }
}

declare global {
  interface Window { google?: GoogleIdentity }
}

let pending: Promise<GoogleIdentity> | undefined

export function loadGoogle(): Promise<GoogleIdentity> {
  if (window.google?.accounts?.id) return Promise.resolve(window.google)
  if (pending) return pending

  pending = new Promise<GoogleIdentity>((resolve, reject) => {
    const script = document.createElement("script")
    const fail = () => {
      window.clearTimeout(timeout)
      script.remove()
      pending = undefined
      reject(new Error("Google sign-in could not load. Check your connection and try again."))
    }
    const timeout = window.setTimeout(fail, 15_000)
    script.src = "https://accounts.google.com/gsi/client"
    script.async = true
    script.onload = () => {
      window.clearTimeout(timeout)
      if (window.google?.accounts?.id) resolve(window.google)
      else fail()
    }
    script.onerror = fail
    document.head.append(script)
  })
  return pending
}
