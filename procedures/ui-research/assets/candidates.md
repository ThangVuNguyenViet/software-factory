# Pick the products to study

The screen to build: {topic}

{screen}

Find the competitors first: the three to five best products (the state of the art) for this job, plus the leader in the local market
the screen serves. Name at least {minimum} real, shipping products whose screen does the same job for a similar audience: those
competitors first, then the products this audience already uses every day, then one best-in-class example from another field. Each
one will be signed up for and tried, so pick products that offer a trial or a free plan. Prefer the live page over a
Dribbble shot or a template gallery: a reference is what a real product ships. For each, give the exact URL of the product's own
screen: the page inside the app (for example the orders page of the admin), a public demo or sandbox, or a public page the product
itself renders (a shared board, a status page). Never a docs, help, support or marketing page: those explain the screen, they are not
it, and their screenshot is no reference. When the screen is only behind a sign-in, give the app's URL anyway; the use step asks the
owner to sign in. Pick one or two more than {minimum}, since a page can fail to capture.

Weigh each by its fit to our product's style, as the ticket or the project names it (for Baron Bier, a Belgian beer house: European
first, then US): `fit` 1 is the closest, 2 near, 3 far. Most candidates should be fit 1 or 2; a far one only when nothing close does
the job.

Return JSON with `candidates`: a list of {{"name": "<product>", "url": "<https page>", "fit": 1|2|3}}.
