# Web page design

Mode: operate. The page is a tool first; the explanation sits under it.

## Idea

The student's own working, rebuilt and typeset, with the wrong piece under a highlighter. Everything else stays quiet so that one mark is the first thing seen. Colours come from what is on the desk: blue ballpoint ink and a yellow highlighter.

Refused: chalkboards, notebook lines, red-pen marking, mascots, confetti, cards of features with icons.

## Layout

- Slim header: the name, then links "How it works" and "Source".
- From 960 px: two areas side by side. Left (5/12), on the ground colour: h1, one sentence, the form, the examples. Right (7/12): the ink field, running to the right edge of the window and from the header to the end of the tool, holding the result.
- Below 960 px: form, then the ink field full width.
- Sections under the tool: text 68ch at most, headings with more space above than below. From 960 px the headings sit under the form and the text under the result, on the same split as the tool. No cards.
- Spacing steps: 4 8 12 16 24 32 48 72 px. Controls 48 px high. Corner radius 6 px on controls, 0 on the ink field.

## Colour

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| --ground | #F1F3FB | #11132A | page |
| --surface | #FFFFFF | #1B1E3E | inputs, tables |
| --ink | #161A38 | #ECEEFB | text |
| --ink-soft | #4A5074 | #B4BADF | secondary text |
| --line | #D2D7EC | #343962 | rules |
| --control | #747BA3 | #7C84B5 | input borders |
| --field | #23308F | #2B3AA6 | ink field, primary button |
| --field-deep | #1A2470 | #232F8A | button hover |
| --on-field | #FFFFFF | #FFFFFF | text on field |
| --on-field-soft | #CCD3F8 | #D3D9FA | secondary text on field |
| --mark | #FFE45C | #FFE45C | highlighter: the slip, the focus ring on the field, nothing else |
| --on-mark | #161A38 | #161A38 | text under the highlighter |
| --error | #B3261E | #FFB4AB | field errors |

The theme follows the system setting. Text is at least 4.5:1, control borders 3:1.

## Type

- Atkinson Hyperlegible Next (variable) for everything. Chosen because 0/O and 1/l/I cannot be confused, which matters in units.
- Atkinson Hyperlegible Mono for the formula, value and answer inputs and for code.
- STIX Two Math for typeset maths, through MathML.
- Sizes in rem: 0.875, 1, 1.125, 1.375, 1.75, 2.25. h1 2.25 (1.75 on phones), result headline 2.25 (1.75 on phones), working 2 (1.25 on phones), so the result is the largest thing on the page. Weights 400, 600, 700. Tabular numerals for numbers.

## The highlighter

A changed node gets the --mark background, --on-mark text, 0.1em 0.2em padding and a 3 px radius. When a new result arrives the mark wipes in once from left to right (260 ms, ease-out, clip-path or background-size). With reduced motion it is simply there. That is the only animation besides 150 ms colour changes on controls. Colour is not the only sign: the line above it names the slip, and the mark has a visually hidden "changed" label.

## Controls

Standard ones. Labels above fields, hint or error below. Primary button: field colour, white text. Examples: plain outlined buttons in a wrapping row. Focus: 3 px outline, 2 px offset, --field on the ground and --mark on the field. States for all: hover, focus, active, disabled, busy.

## Words

Plain sentences to a student. Name the slip, never the student: "Calculator was in radian mode", not "You forgot". No exclamation marks.
