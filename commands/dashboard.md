---
description: Open the SDLC dashboard - requirements, the running workflow, approvals, activity and token use in a web page
argument-hint: "[serve]"
---
Show the user the SDLC dashboard for this project.

- Default: run `sdlc dashboard --open`. It writes `.sdlc/dashboard.html` and opens it in the browser. Give the user
  the path too, in case the browser didn't open (for example over SSH).
- If the argument is `serve`, or the user wants it to stay up to date: run `sdlc dashboard --serve --open` in the
  background and give them the URL it prints (http://127.0.0.1:8765/). It rebuilds on every load and refreshes every
  15 seconds. Stop it when they are done.
- Then give a two-line summary from `sdlc workflow status`: what is running and anything that needs them.
