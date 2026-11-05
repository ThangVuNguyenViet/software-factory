# Superagent UI tour (2026-11-04)

Red boxes mark what was added to stock DeepSeek Superagent; green boxes mark stock parts. Each project has its own panel and engine, and its header now shows the repository name.

## 0. Repository name in the header (added)

Every project panel shows its repository next to "Superagent", so you can tell the four panels apart.

![Repository label](superagent-tour/0-repository-label-in-header.png)

## 1. Overview tab (stock)

What waits for you comes first, then the last 24 hours and the executor.

![Overview](superagent-tour/1-overview.png)

## 2. Execution tab: worker activity line (added)

Each open ticket row shows "Working / Idle · N tool calls · last action".

![Execution](superagent-tour/2-execution-activity-line.png)

## 3. Ticket page top (stock)

Status, who asked, "Open on GitHub", "Open Session", mandate details.

![Ticket page](superagent-tour/3-ticket-page-top.png)

## 4. Changes and Message the worker (added)

"Changes" lists the files the worker changed; click a file for its diff. "Message the worker" sends text straight to the worker, with no GitHub comment (Cmd/Ctrl+Enter sends); an idle worker wakes up.

![Changes and message box](superagent-tour/4-changes-and-message-box.png)

## 5. Comment on a line (added)

Hover a changed line, click "+", and the comment goes straight to the worker.

![Line comment](superagent-tour/5-plus-comment-on-a-line.png)
