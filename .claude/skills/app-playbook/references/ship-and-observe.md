# Ship and observe

`shipping-and-launch` has the generic pre-launch checklist. This is what we add or do differently.

## Ship

- **Every merge goes to production by itself** (staging first, then production, within about 30 minutes). Speed comes from
  small reversible changes, not from a release train.
- **Images built once**, promoted from staging to production unchanged.
- **Migrations run as their own step** before the new app starts, never inside the app's start command.
- **A release watch** compares the new release with the last one for about 15 minutes and rolls back a regression by itself.
- **A stuck-release check** alerts when a merge has not reached staging or production in time.
- **Zero-downtime swap** (Kamal + kamal-proxy or equivalent): health-checked new container, then cut over.
- **The database on its own server** once there are paying users; continuous WAL archive plus nightly dumps, restore tested.
- **Secrets** in SOPS + age, one key per machine that deploys, its public key listed as a recipient in `.sops.yaml`.
- **Infrastructure as code** (Terraform for DNS, tunnels, servers); import existing resources so the first plan changes nothing.
- **Owner-only:** manual deploys and rollbacks, the release kill switch, production freezes, destructive migrations, billing.
  An agent prepares the PR; the owner merges or applies.
- **Feature switches** per tenant with owner, expiry and reason; an off switch closes every way in (screens, API routes with 404,
  jobs, bot behaviour), each with a test. A switch goes on in the change that finishes an agreed screen; what the owner has not agreed to stays off.

## Observe

- **Errors** to a free hosted tier (PostHog error tracking) when the payload is scrubbed of personal data; self-host only when
  it cannot be.
- **Uptime** by heartbeat: the app or the nightly watch pings a free monitor (Healthchecks.io); silence alerts.
- **Night watch**: a scheduled script checks production against known answers and opens an issue or pushes an alert when one
  drifts. Scripts do the checking; an agent is woken by the result, never polls.
- **Alerts** to one push channel the owner reads on the phone (ntfy or similar); log the HTTP answer of every send.
- **Product analytics** from day one for the activation event and the sign-up source ([launch](launch.md)).
- An environment is done when it reproduces a known answer from its own data, not when its screens load.
