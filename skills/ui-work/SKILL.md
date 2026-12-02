---
name: ui-work
description: Build or change screens - plan the screens and every state, reuse the project's components and styles, and check the result in a real browser with screenshots at each size. Use in the UI change workflow, or whenever a change alters what users see.
---

# UI work

## Plan the screens (.sdlc/ui/<REQ>.md)
For each screen: its route or how to reach it (login, test data), the states to cover (default, empty, loading,
error, long text, no permission, whatever applies), and the sizes to check (default 390px phone and 1280px desktop;
add tablet when the project supports it). Name the existing components and styles you will reuse (find them first:
the component folder, the design tokens or Tailwind config, a similar screen). Note accessibility needs: labels,
keyboard order, focus, contrast. If there is a design, link it and list where you may differ.

## Build
- Match the project's look: its components, spacing, colours and fonts. No new styling system or library unless the
  requirement asks for it.
- Tests check what the user sees: visible text, roles and labels, states. Prefer the project's test tools (React
  Testing Library, Playwright, Detox, ...).

## Check it in a browser
1. Start the app with the project's dev command (from `.sdlc` docs or package.json) in the background, and wait until
   the URL answers.
2. Take a screenshot of every screen and state at each size into `.sdlc/ui/<REQ>/<screen>-<state>-<width>.png`.
   With Playwright available: `npx playwright screenshot --viewport-size=390,844 --full-page <url> <file>`; for a
   state that needs clicks or data, write a short Playwright script in the scratch area. If the project already has
   e2e tests, a test can save the screenshots instead. A browser tool in the session works too. If none is possible
   (no browser, the app needs a device), say so, describe what you checked instead and escalate the visual check to
   the user rather than skipping it silently.
3. Look at each screenshot (read the image): overflow, cut-off or overlapping text, alignment, spacing, wrong
   state, broken images, and differences from the design. Fix and shoot again.
4. Check keyboard: Tab order reaches every control and focus is visible; inputs and icon buttons have labels.
5. Stop the dev server. Keep only the final screenshots; they are committed with the work so reviewers see them.

Mobile apps (React Native/Expo): use the web build when the project has one; otherwise the simulator's screenshot
command (`xcrun simctl io booted screenshot`, `adb exec-out screencap -p`), and say which device was used.
