// Only the configured HTTPS origin supplies the host. Each handler selects
// its own Mac API resource and query parameters.
export function apiEndpoint(baseUrl, resource) {
  try {
    const base = new URL(baseUrl)
    if (base.protocol !== "https:" || base.username || base.password ||
        base.pathname !== "/" || base.search || base.hash) return null
    return new URL(`/v1/${resource}`, base)
  } catch {
    return null
  }
}

export async function boundedJson(response, maxBytes) {
  const reader = response.body.getReader()
  const chunks = []
  let bytes = 0
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      bytes += value.byteLength
      if (bytes > maxBytes) throw new Error("Oversized response")
      chunks.push(value)
    }
    return JSON.parse(Buffer.concat(chunks).toString("utf8"))
  } finally {
    await reader.cancel()
  }
}
