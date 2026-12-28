# slipfind: design

## Problem

You worked an engineering problem, got -24.2, and the formula says 12.26. The method was right, so somewhere there is one small slip: radian mode, a diameter used as a radius, Celsius left as Celsius, a missing bracket. Finding it means redoing everything. Solvers only give you the right answer again.

slipfind takes the formula, the inputs and your wrong number, and looks for the slip that produces exactly that number.

## Prior art (checked 2026-12-28)

- Tutoring research calls systematic slips "malrules" or "buggy rules". Van der Hoek, Jeuring and Bos, [Buggy rule diagnosis for combined steps through final answer evaluation in stepwise tasks](https://arxiv.org/abs/2507.13651) (2025), diagnosed 29.4% of 1,939 quadratic-equation steps from the final answer alone, all steps a single-rule service could not diagnose. On a 115-step subset it agreed with teachers in 97% of cases.
- [MalruleLib](https://arxiv.org/abs/2601.03217) (2026) turns documented maths misconceptions into executable procedures, for training and evaluating educational AI.
- Web, GitHub and PyPI searches found no command-line tool that does this for a formula the student types in. That is absence of evidence from a handful of searches, not proof.

## Approaches considered

1. **Mutate the formula and inputs, compare numbers (chosen).** Deterministic, offline, every result can be recomputed by hand.
2. Ask a language model. Flexible, but it can invent a plausible slip that does not give your number.
3. Look only at the ratio between the two answers. Simple, but it misses anything inside a sum, a sine or a logarithm.

## Rules that matter

- A slip is reported only if it reproduces the number to the digits the student wrote.
- Searching many slips will sometimes hit by luck. Every reported match says how many slips were tried and, when the number has enough digits to judge, roughly how many lucky hits to expect.
- Two slips at once are searched only if no single slip fits, and shown only when luck is an unlikely explanation.
- No match is a normal result and is reported as such.

## Checking the luck estimate

Measured on 2026-12-28 with eight formulas and random wrong numbers within a factor of e of the right answer: at two and three significant digits (about 400 numbers per formula), chance single-slip matches happened less often than the estimate for every formula, usually about half as often. The estimate is rough and leans cautious. At four digits the sample (40 per formula) was too small to say.

## Not goals

Solving problems, checking units of the formula, symbolic algebra, marking students.
