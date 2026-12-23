---
name: prototype
description: Make a new screen or flow as a polished, clickable prototype built from the app's own components on made-up data, so the owner can play with it before anything is wired. Use after the shape is decided and before building, for any new screen, new flow or big redesign. Skip it for small fixes and for work nobody sees.
---

# Prototype

The owner opens a link, clicks through the feature as if it worked, and says what to change. Wiring starts after that. The
prototype is the real screen on made-up data, so none of it is drawn twice.

1. **Read the look.** The app's design notes, its components and the screens next to this one.
2. **Write the screen where it will live.** A real component in the app's source, made from the app's own parts, that gets its
   data and actions passed in. Nothing in the shipped app opens it yet. Only the data is made up, and it sits in a page
   beside the app (CareHub: `apps/carehub_inbox_web/harness/`). Use believable names, prices and messages, in the app's
   languages, marked as samples. Never real customers.
3. **Make it act.** Every button does what it will do: move on, save, undo, fail. Include empty, loading, error and full,
   each one click away. A button that does nothing is a finding.
4. **One version, or three.** One when the app already answers how it should look. Three that differ in layout, not colour,
   when it doesn't, with a small bar on top to switch between them.
5. **Polish before the owner sees it.** `impeccable` and `design-os` on pictures of every state, at desktop and phone width.
   Fix what they find. Words go through `humanizer`.
6. **Hand over a link.** Publish it as a private Claude artifact and click it through there first. Say in two lines what to
   try and what is still open.
7. **Change it until the owner says yes.** Update the same link. Drop the versions that lost, code included. Put the yes, its date and the
   picture on the repo's agreed list.
8. **Then build.** Replace the made-up data with the real source and leave the screen alone. It is finished when users see it and the old screen is gone. Keep the made-up page: it is the
   picture the finished screen is compared with.

## The link

A Vite app: bundle the page and publish the folder's files.

```sh
node .claude/skills/prototype/scripts/bundle.mjs <app folder> <page> <new empty folder> "<query the page starts with>"
```

The artifact cannot reach a server, so the page answers its own calls with the made-up data. Give the page a plain title.

A Flutter app: a second entry file that shows the real widgets on made-up data, built with
`flutter build web -t <entry> --no-web-resources-cdn --base-href ./`. Not tried yet. If the widgets pull in native code that won't build for the
web, pass that part in too, or open the prototype on the owner's Mac.

A new app with no components yet: make its first few here. They are the start of the design system.
