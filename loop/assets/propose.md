# Nothing is queued: propose the next feature

Run the `propose` procedure from software-factory, not the steps by hand. Its lookups (the effort's map and frontier, earlier research, memory, closed issues, the owner's past grill answers) and the filing of tickets are scripts; you pick the idea, run the grill, research what is missing and write the explainer.

    {checkout}/bin/skill-run {checkout}/skills/propose --workdir <this project's checkout> --input start.json

`start.json` holds `signal` (what points at a new idea: a product signal, an open owner decision or a failing metric, with links) and `map` (the lane's effort map issue, or empty). Propose only what the product, the owner's open decisions or a failing metric points at; never invent scope. When the procedure decides nothing is worth proposing, stop there.

The explainer page is published where the owner reads pages, the same way as a review page (`{checkout}/bin/ship-publish`'s adapter for this harness), and its link goes in your report; the owner accepts it before any ticket is filed for something new that people will use. A bug fix, a data change or a chore files one ticket with `{checkout}/bin/file-tickets` and skips the explainer.

Return `proposed`: the ticket numbers the procedure filed, or `none` when the product has nothing worth proposing.
