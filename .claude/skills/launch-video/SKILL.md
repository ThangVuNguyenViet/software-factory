---
name: launch-video
description: "Make a short launch video of our own app, from one story to a finished vertical file: film the real app with the repo's own script, edit it in code with HyperFrames, put sound to it, measure it, have it judged by someone who did not make it, and hand it over with its post text. Use for a TikTok, Reels, Shorts or launch clip of an app we build, or to redo one after the app changed. For which videos to make see `launch-skills/social`; for generated or avatar footage see `launch-skills/video`."
---

# Launch video

One story, about 20 seconds, 1080x1920, understood with the sound off. Only what the real app did. No paid clip, voice or account: those, and publishing, need the owner's yes.

## Steps

1. **Story.** One line: who, what goes wrong or right, what they have at the end. A screen tour is not a story. Then a beat table: seconds, what the viewer sees, caption (up to 7 words), source of the claim. Every caption is a claim: find it in the app or on its approved site words, or drop it. Copy goes through `humanizer`.
2. **Film the real app** with the repo's own filming script, on today's main. Add a story or a larger size to that script; do not write a new recorder.
   - Film at 3 times the size, so a zoom stays sharp. The edit shows about 350 to 500 CSS pixels across the phone.
   - Have the recorder write the times of what happens (keys, presses) in a file beside the film. Sound and cuts come from it.
   - Watch the raw film once before editing: is every answer on screen the right one for its question? Replayed model answers can go to the wrong question and nothing fails.
   - Turn spell-check marks, tips and trial banners off or crop them out.
3. **Cut** the film into one clip per beat, cropped to the part that matters (`ffmpeg -ss … -vf crop=…`, `-crf 12 -g 15`).
4. **Edit** in HyperFrames: `npx --yes hyperframes@0.10.62 init <name> --example blank --non-interactive`, then one `index.html`. `scripts/cam.js` moves the view: `cam(tl, "#clip", 840, [[time, x, y, width, glide seconds], …])`.
   - One readable thing per beat. Size the panel to it (a single line of the app can fill the width) instead of showing a whole page small.
   - Text inside x 120 to 960 and y 290 to 1580: outside that the apps draw their buttons. Captions 70 px or more, broken between phrases by hand.
   - Something moves in the first second. Show the question, then the answer; never both at once.
   - Show the result of each press: the sent message, the confirmation.
   - Keep `<video>` elements in a plain container; a container with its own `data-start` breaks frame timing. Each clip runs to the start of the next, or the cut flashes.
   - Fonts, scripts and clips are local files.
5. **Sound.** The app's own sound where it has one (`scripts/piano.py` plays recorded key presses on a sampled piano), else a quiet bed we own and a soft tick on each press. Write down every licence and the credit line it needs.
6. **Render and measure.** `npx hyperframes check` exits 0. `npx hyperframes render --video-frame-format png -q delivery`, then `scripts/finish.sh` levels the sound to -14 LUFS and fails on a black frame or a wrong level. `scripts/sheets.sh video.mp4 folder <cut times>` makes the review pictures. Look at all of them, the cuts too.
7. **Judge.** A fresh reviewer gets the video, the sheets, the beat table and the app's approved claims, not your reasons. It scores hook, readability, motion, pacing, truth, sound, composition and polish, and lists the largest faults with their second. Fix what holds up, then render once. Then a cheap model that knows nothing gets `phone.png` and says who it is for and what happens: a wrong answer is a fault in the video. Stop when both read it right; more than three rounds means the story is wrong.
8. **Hand over** the file, a strip of its beats, and the post text with the credit line. Say what nobody could check: agents do not hear, so a person listens once. Say what must be true before it is posted (a live download, a public page). Keep the composition and clips with the file, so the next version is a re-cut.

## What it costs

Measured on the first two videos (four CPU cores, no graphics card, Dec 2026):

| Step | Time |
| --- | --- |
| Film a 35 s web app story at 3x | 100 s |
| Film 18 s of a Flutter app at 3x, from its test run | 45 s |
| Stills of 14 moments | 10 s |
| Render and level a 23 s video | 35 to 60 s |
| Fresh review of two videos | 2 min, 156,000 tokens |
| Viewer who knows nothing, both videos | 30 s, 81,000 tokens |

No licence, service or generated clip was paid for. The first pass of each video needed one round of fixes.

## Where it comes from

| Peer | Taken | Left |
| --- | --- | --- |
| [HyperFrames](https://github.com/heygen-com/hyperframes) (Apache 2.0) | The engine: HTML to the same MP4 every time, `check`, stills | Its hosted studio and cloud render |
| [OpenMontage](https://github.com/OpenMontageInc/OpenMontage) (AGPL-3.0) | Fixed stages, a claims check, review of the finished file | The code; [its own issue 202](https://github.com/OpenMontageInc/OpenMontage/issues/202) says its videos converge on one look |
| [Harvey's film engine](https://www.harvey.ai/blog/how-harvey-is-building-a-frontier-marketing-org) | Storyboard first, contact sheets, a small reused engine | Making films by the dozen |
| [frame-review](https://github.com/Quegenx/agent-skills) | A judge who sees only the sheets, cut strips, the thumbnail test | Six rounds |
| [video-use](https://github.com/browser-use/video-use) (MIT) | Look at every cut after rendering | Its transcript editing, which needs a paid voice service |
| Remotion | Nothing | [Paid above three employees](https://www.remotion.dev/license) |

For talking heads, generated footage or a long demo, start from `launch-skills/video/SKILL.md` instead.
