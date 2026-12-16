# Data, legal and AI cost

## Personal data

- Map what personal data the app touches, where it is stored, and which country each processor is in, before launch.
- Minimise: do not store what the feature does not need. Redact before text reaches a model.
- When a law makes storing customer data costly (data-localisation, cross-border transfer filings), keep the data on the
  user's machine: a control plane that holds no customer content, and a data plane per customer (local, or a cloud region the
  law allows). A per-country policy table decides which places are allowed.
- Where such a law applies, never relay raw customer text through our servers abroad; the client calls the provider directly.
- Keep the cross-border transfer and processor list current; adding a new hosted tool means adding it to that list.
- Terms say who is the controller and that the customer instructs the AI transfer.
- `security-and-hardening` for input handling, sessions, secrets and dependency audits.

## AI usage and cost

- Development and tests never use a paid API key: development goes through the owner's subscription and waits out rate
  limits; tests replay recorded calls.
- The model writes every reply from real data under short principles; no reply rules, keyword routers or output filters in code.
  Quality is measured offline by evals with a judge, and a model switch needs an eval run.
- Sell the app, not tokens: a subscription carries the margin; AI usage is a prepaid wallet near cost, or credits with a
  ledger (one pool per account, grants per plan and period, every spend an append-only row).
- Show the balance as money or as a count the user understands ("$7.40, about 1,200 replies left"), not as an abstract unit.
- Let users bring their own key or plan as an option; keep their key only on their machine or encrypted at rest.
- Rate-limit costly starts per user per ten minutes and per day.
- Pricing, credits and trials are billing: an agent prepares the PR with a formal model of the invariants; the owner merges.
