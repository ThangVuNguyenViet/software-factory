"""Signal tickets (sf#830; carehub ADR-0020, the closed improvement loop of carehub#1238): the night watch files one GitHub issue per
production error, labelled night-watch and signal. The dispatcher takes it as a settled bug (never grilled; the owner is asked only at
Merge), starts at most 3 signal builds per 24 hours per repository (Serious first), starts one more fix when the loop says the error is
still firing, and puts a second miss in front of the owner."""
from __future__ import annotations

import re

LABELS = ('night-watch', 'signal')
CAP = 3                                   # signal builds started per 24 hours per repository (owner, 7 Dec 2026, carehub#1238 Q6)
WINDOW_S = 24 * 3600
BUILD_MARK = '<!-- dispatch:signal-build -->'      # one comment per signal build started: the cap counts these
DECIDED = 'ADR-0020 (owner, 7 Dec 2026): a signal ticket is a settled bug; the owner is asked only at Merge'
