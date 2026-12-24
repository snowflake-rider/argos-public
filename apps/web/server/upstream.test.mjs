import assert from "node:assert/strict"
import test from "node:test"
import { boundedJson } from "./upstream.mjs"

test("JSON limits count bytes across chunks and cancel an oversized stream", async () => {
  const bytes = Buffer.from('"길"')
  let cancelled = false
  const response = () => new Response(new ReadableStream({
    start(controller) {
      controller.enqueue(bytes.subarray(0, 2))
      controller.enqueue(bytes.subarray(2))
      controller.enqueue(Buffer.from(" "))
      controller.close()
    },
    cancel() { cancelled = true },
  }))
  assert.equal(await boundedJson(response(), 6), "길")
  await assert.rejects(boundedJson(response(), 4), /Oversized/)
  assert.equal(cancelled, true)
})
