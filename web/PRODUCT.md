# Product

<!-- impeccable:product-schema 1 -->

Written from the repo and the owner's brief of 2026-12-31. Lines marked (inferred) were not confirmed with the owner.

## Platform

web

## Stack

Static HTML, CSS and ES modules on GitHub Pages. The Python engine in `src/slipfind` runs in the browser through Pyodide, so the page and the command line give the same answers. (inferred)

## Users

Students with a worked problem whose number does not match the answer. They are at a desk or on a phone, with the calculator still in their hand, and most have never opened a terminal. Second: people checking an answer key. (inferred)

## Product Purpose

Name the slip that turned the right method into the wrong number. Success is the student saying "oh, radians" and fixing it themselves.

## Positioning

It reports a slip only if that slip reproduces the student's number to the digits they wrote, and says how likely a chance match is. No AI, nothing sent to a server, every result can be redone by hand.

## Capabilities and Constraints

- Needs the formula, solved for what was calculated, and every input.
- Does not solve problems, check the choice of formula, or mark students.
- "No slip found" is a normal answer and is said plainly.

## Product Principles

1. Show the working, not a verdict.
2. Never sound surer than the numbers allow.
3. Accept what students type; when it can be read two ways, ask instead of guessing.
4. The student's input is never lost or sent anywhere.

## Accessibility & Inclusion

WCAG 2.2 AA. Works by keyboard, at 200% zoom, at 320 px wide, and with reduced motion.
