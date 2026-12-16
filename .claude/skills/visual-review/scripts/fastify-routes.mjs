// Preloaded with `node --import` by the fastify-routes layer: every Fastify instance announces itself on the
// `fastify.initialization` diagnostics channel when it is created, before any route is added, so an onRoute hook on it sees every
// route of the app, including those registered in prefixed child scopes. Each route is appended to DESIGN_ROUTES_OUT as a JSON line.
import { subscribe } from 'node:diagnostics_channel'
import { appendFileSync } from 'node:fs'

const out = process.env.DESIGN_ROUTES_OUT

if (out) {
  subscribe('fastify.initialization', ({ fastify }) => {
    fastify.addHook('onRoute', (route) => {
      appendFileSync(out, `${JSON.stringify({ method: route.method, url: route.url, prefix: route.prefix || '' })}\n`)
    })
  })
}
