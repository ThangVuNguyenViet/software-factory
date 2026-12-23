# AGENTS.md

<!-- Keep under 100 lines. Facts about this repo only: no delivery workflow (that lives in the Claude project instructions). -->

## Layout
- `<dir>/`: what lives there.

## Checks (run the ones for what you changed)
- `just verify-changed`: lint, typecheck and tests of the changed packages.
- `just verify`: everything; runs on the owner's Mac or CI.

## Agreed
- `docs/agreed.md`: what the owner agreed about how it looks and works, dated, with pictures. The newest line wins over every other file. Add a line the day it is said; never prune it.
- A visible change comes only from the owner's ask, a line on that list, or a repair back to one of those. Anything else is a line in the reply, not in the diff.

## Stack rules
- See software-factory `standards/<stack>.md`; list only this repo's exceptions here.

## Cloud or local
- Cloud threads can: <what runs in the cloud setup script>.
- Needs a local thread: <Mac-only tools, VPN, private services>.

## Owner-only
- <deploys, secrets, production data>.
