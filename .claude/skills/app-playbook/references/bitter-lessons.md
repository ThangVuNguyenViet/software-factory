# Bitter lessons

What cost the most in months of building one app with many agents. More rules, scripts and agents did not help: the rule against most of these was already written down when it was broken.
So each lesson names the moment that catches it. **A lesson with no such moment is not learned yet.** Keep this page to one screen: a new lesson replaces or sharpens an old one.

| # | What happened | What we do now | What catches it |
|---|---|---|---|
| 1 | "Works" was reported on thousands of green tests, replayed AI answers, and a run that read the screens as text and opened about 15 of 1,000 pictures. The owner opened the app and saw what was wrong first | A person-like run decides (step 6). Every picture is taken to be looked at, right then | The report has one picture per goal and what looked odd in it. A goal with no picture is "not used yet". A fresh agent that sees only the goals and the pictures says what is odd: tried on twelve old screens, it named the known faults without being told of them. Whoever passes it on repeats one goal in the app, and if it differs the report is void |
| 2 | Agents changed screens nobody asked about: "fixes", "consistency", "clearer words". In one day eight pieces of work did it | A visible change comes from the owner's ask or the agreed list. A better idea is a line in the reply, not a commit | The reviewer works out from the diff which screens changed and looks at them. What is not on the agreed list comes out. A line this branch added counts only with a link to the owner's message |
| 3 | Decisions lived in chats, notes and pictures. A clean-up deleted the agreed pictures, and a check then enforced an old screen. In one week the owner had to say "I already told you" about 35 times | One dated list in the repo, with the owner's words and the pictures. The newest line wins, nothing on it is deleted | Work starts from it and review compares with it. A check that pins a screen names its line. "I already told you" stops the work until the line is on the list and whatever taught the opposite is gone |
| 4 | The approved page waited behind a switch while users still saw the rejected one | An agreed screen is finished when it is on and the old one is gone | Step 6 signs in as an ordinary new user, with no switch set by hand. Landing on the old screen is a fail |
| 5 | In one week 183 threads ran on features, side products and films, while nobody could finish the first path alone | One goal at a time, written as what a user can do today. Side work waits. One owner for everything visible | The issue for the second feature links the report of the first path being reached. No link, it waits |
| 6 | Apps were built before anyone had asked for them | The market check comes first, with pass marks set in advance | The issue links what somebody outside said or paid, under a label, never their name |
| 7 | We designed our own answer to what a good peer had solved, and handed the user a list of steps | Copy the peer. The product does the work, the user presses | "Done when" says what the user still does by hand and why nobody else can |
| 8 | The same hole was patched three to six times, one case at a time | After the second miss, change the rule: name what may pass and refuse the rest | The reviewer invents cases that are not in the fix. A second hole of one kind sends the design back |
| 9 | Undo, an old card or a retry could do what the owner had never chosen, such as sending by itself | What cannot be taken back needs its own press, every time | The review lists every way into it ([how](build-and-verify.md#review)) |
| 10 | Joined commands hid a failed merge or push, and an empty or stale branch was merged. Again and again | Merge, check, push and open the pull request are separate steps | Three things read: the diff against main just before, the head commit named in the merge call, and "merged" read back after it |
| 11 | "Done" for a release, a sync or a payment that had never run for real | Done after one real run, with the old way still in place | The proof links the other side: the store's order, the bank's payment, the release as downloaded |

## Where a script belongs

- **Yes:** opening the app, putting it in a state, sending as a made-up customer, reading back a row or a file. And facts with one right answer: money, permissions, private data, migrations, lost work.
- **No:** whether a person can use it, whether the AI's answer is good, whether a screen makes sense. A replayed AI answer proves only that the app can carry an answer.

Where `principle-prove-it-works` says to script the check, it means the first list.
