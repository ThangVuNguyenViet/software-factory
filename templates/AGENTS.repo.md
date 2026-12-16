# AGENTS.md

<!-- Keep under 100 lines. Facts about this repo only: no delivery workflow (that lives in the Claude project instructions). -->

## Layout
- `<dir>/`: what lives there.

## Checks (run the ones for what you changed)
- `just verify-changed`: lint, typecheck and tests of the changed packages.
- `just verify`: everything; runs on the owner's Mac or CI.

## Stack rules
- See software-factory `standards/<stack>.md`; list only this repo's exceptions here.

## Cloud or local
- Cloud threads can: <what runs in the cloud setup script>.
- Needs a local thread: <Mac-only tools, VPN, private services>.

## Owner-only
- <deploys, secrets, production data>.
