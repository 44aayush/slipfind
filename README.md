# slipfind

You worked a problem, got -24.2, and the answer should be 12.26. The method is right, so there is one small slip somewhere: radian mode, a diameter used as a radius, Celsius left as Celsius, a missing bracket. slipfind finds it.

Give it the formula, your inputs with units, and your wrong number. It tries the common slips and reports the ones that give exactly your number, to the digits you wrote. It runs offline and uses no AI, so you can check every result by hand.

**Use it in your browser: <https://44aayush.github.io/slipfind/>.** Nothing to install, and your numbers stay on your device.

It also works on the answer key: put the book's number in as your answer to see what the book did differently.

## Install the command line version

Requires Python 3.10 or newer and has no runtime dependencies.

```bash
uv tool install git+https://github.com/44aayush/slipfind
```

Or from a local clone:

```bash
uv tool install .
```

## Examples

### 1. Calculator left in radian mode

```bash
slipfind "m*g*sin(theta)" m=2.5kg g=9.81 theta=30deg --got -24.2
```

```
Formula gives  12.2625
You got        -24.2

1 slip gives your number:
  1. calculator was in radian mode  (-24.2315)

Tried 37 slips. Expect about 0.01 to match by luck.
```

### 2. Forgot the final reciprocal

```bash
slipfind "1/(1/R1+1/R2)" R1=100ohm R2=220ohm --got 0.0145
```

```
Formula gives  68.75
You got        0.0145

1 slip gives your number:
  1. forgot the final reciprocal (computed 1/R1+1/R2 instead of 1/(1/R1+1/R2))  (0.0145455)
     same number: typed 1/1/R1+1/R2 instead of 1/(1/R1+1/R2); flipped fraction 1/(1/R1+1/R2) upside down; multiplied instead of divided in 1/(1/R1+1/R2)

Tried 40 slips. Expect less than 0.01 to match by luck.
```

### 3. Two slips at once

```bash
slipfind "F*sin(theta)/(pi*d^2/4)" F=12.5kN theta=35deg d=18mm --got -84.13MPa
```

```
Formula gives  28.1752 MPa
You got        -84.13 MPa

No single slip gives your number.

1 pair of slips gives your number:
  1. calculator was in radian mode; d: used the radius where the diameter belongs (halved)  (-84.1326 MPa)

Tried 983 pairs. Expect less than 0.01 to match by luck.
```

### 4. Area converted with 100 instead of 10,000

```bash
slipfind "F/A" F=1.2kN A=8cm^2 --got 15000
```

```
Formula gives  1.5e+06
You got        15000

1 slip gives your number:
  1. A: converted cm^2 with 100 instead of 10,000  (15000)
     same number: answer off by a factor of 0.01

Tried 25 slips. Expect less than 0.01 to match by luck.
```

## Writing your answer

- A `--got` value without a unit is read as SI.
- Write the digits you have. A slip must reproduce them all, so `24.2` accepts 24.15 to 24.25.
- Trailing zeros: `--got 34900` is tried first as exact, then as rounded to 4 and to 3 significant figures (never fewer than 2). When a rounded reading is used, the output says so. If the zeros are exact, write `34900.` with a decimal point; if you rounded, `3.49e4` says so directly.

## Writing formulas

- `2x`, `2 pi r`, `m g h`, `1/2 m v^2` and `F = m*a` all work. When slipfind had to interpret what you wrote, it prints the formula as it read it.
- Input that calculators read in two ways is refused with both readings shown: `1/2x` could be `1/(2*x)` or `(1/2)*x`.
- An equation must be solved for what you worked out: `P = n*R*T/V`, not `P*V = n*R*T`.

## Units supported

Units can be multiplied, divided and raised to powers: `mm^4`, `kN*m`, `W/m^2`, `L/min`, `J/(kg*K)`, `m/s²`, `1/s`. `W/m^2*K` is refused because it can be read two ways; write `W/(m^2*K)`. So are `ms^-1` (write `m/s` or `1/ms`) and `kNm^2` (write `kN*m^2`), and `lb` per area or times a length, which usually means a force (write `psi`, `lbf/in^2` or `lbf*ft`). The building blocks are:

- SI bases with prefixes (`p`, `n`, `u`, `µ`, `μ`, `m`, `c` for `m` only, `k`, `M`, `G`): `m`, `g` (SI `kg`), `s`, `N`, `Pa`, `J`, `W`, `V`, `A`, `ohm`/`Ω`, `F`, `H`, `Hz`, `C`, `T`, `Wb`, `S`, `L` (`mL`, `uL` only), `eV`, `mol` (`p` to `k`), `kWh`, `mAh`.
- Time, length, mass, angle: `min`, `h`, `day`, `in`, `ft`, `yd`, `mi`, `lb`, `tonne`, `rad`, `deg`, `°`, `rev`, `%`.
- Speed, force, energy, power, volume: `rpm`, `kmh`, `mph`, `lbf`, `kip`, `cal`, `kcal`, `hp`, `gal` (US).
- Pressure: `bar`, `mbar`, `atm`, `psi`, `ksi`, `mmHg`, `Torr`, and gauge pressures `barg`, `psig`, `kPag`, `MPag` (converted to absolute Pa; not allowed inside a compound unit).
- Temperature: `K`, `degC`, `°C`, `degF`, `°F` (also `deg C`, `deg F`). Inside a compound such as `J/(kg*degC)` they mean a temperature difference.

## Slips it knows

Tier 1 (very common):
- Radian mode when degree inputs appear inside trig or inverse trig is read in degrees; degree mode when trig is used.
- Missing unit conversions (one input at a time, or all inputs), including Celsius/Fahrenheit left unconverted to Kelvin, gauge pressures (`barg`, `psig`, `kPag`, `MPag`) used without absolute offset, and degree inputs used outside trig.
- Units with a power converted with the plain length factor: `cm^2` with 100 instead of 10,000, on an input or on the answer.
- Halved or doubled length inputs or radius/diameter names (`r`, `d`, `D`, `radius`, `diameter`, `dia`, `rad`).
- Lost brackets when typing: `a/(b*c)` -> `a/b*c`, `a/(b+c)` -> `a/b+c` (including leading products/quotients), `(a+b)*c` -> `a+b*c`, `(a+b)/c` -> `a+b/c`, `x^(a/b)` -> `x^a/b`, `(a*b)^n` -> `a*b^n`, `(a/b)^n` -> `a/b^n`, `(-a)^n` (even `n`) -> `-a^n`.
- Dropped power (`x^n` -> `x`), forgotten `sqrt`, forgotten final `1/(...)` reciprocal.

Tier 2 (plausible):
- Swapped `+` and `-`, dropped unary minus, swapped `sin`/`cos`, inverted `tan`, swapped `ln`/`log10`, `x^2` evaluated as `2*x`.
- Dropped constant factor or constant divisor (`0.5`, `1/2`, `4` in `4/3`, `pi`, etc.), multiplied instead of divided and vice versa, upside-down fraction, flipped answer sign.
- Answer off by `10^+-3`, `10^+-6`, `60`, or `3600`.
- Two inputs of the same dimension or same variable stem swapped.
- `g` approximated as `9.8`, `9.81`, or `10`; `pi` approximated as `3.14` or `22/7`.
- Intermediate rounding of non-root operations (2 or 3 sig figs) or of a single subexpression (1, 2, or 3 sig figs).

Tier 3 (unlikely):
- Answer off by `10^+-1` or `10^+-2`.
- Dropped factor, divisor, or term.
- Transposed adjacent digits or decimal point shifted by one place in an input.

If no single slip matches, `slipfind` checks pairs of Tier 1 and Tier 2 slips (up to 40,000 evaluations and 5 seconds) and shows up to 3 matches when luck is low.

## Reading the luck number

Every report estimates roughly how many candidate slips could fall within your written rounding tolerance by chance alone, based on the density of other candidate values near your number:

- It is a rough density estimate, not a guarantee: even a small luck number can still be a coincidence, especially with few significant digits, and if the tolerance is as wide as the number itself (`--got 0` or `tolerance >= |got|`), luck cannot be estimated at all.
- Around `0.01` to `0.5`: plausible match, though treat as a hint when few digits are given.
- Above `0.5`: high chance of coincidence; provide more significant digits if available. For pairs, if expected luck exceeds `0.5` or cannot be estimated, pair results are suppressed.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | a slip was found, or your number matches the formula |
| 1 | no slip found |
| 2 | a problem with the input |
| 3 | internal error |

When output is redirected to a file or a pipe it is written as UTF-8, also on Windows. Set `PYTHONIOENCODING` to choose another encoding.

## Limits

- Does not check dimensional consistency of the formula or solve equations symbolically.
- Formulas are limited to 1000 characters, 200 numbers, names and operators, and standard scalar math (`+ - * / ^`, `sin`, `cos`, `tan`, `asin`/`arcsin`, `acos`/`arccos`, `atan`/`arctan`, `sinh`, `cosh`, `tanh`, `sqrt`, `exp`, `ln`, `log10`, `log2`, `abs`). `log` is rejected as ambiguous (`ln` vs `log10`). Comments (`#`) and hex/octal/binary literals (`0x10`) are rejected.
- `25C` is parsed as 25 coulombs and `77F` as 77 farads (a note is printed); write `25degC` or `77degF` for temperatures.
- Write temperature differences in K (`dT=15K`). `15degC` always means the temperature 288.15 K.
- Give angles in degrees as inputs (`a=30deg`). A bare number inside `sin` is radians.
- A name written together is one name: `mgh` is a single input. Write `m g h` or `m*g*h`.
- Cannot diagnose mistakes in the formula structure itself that are not covered by the slip rules above.

## Running tests

```bash
uv run --with pytest python -m pytest -q
```

## Web page

The page in `web/` runs this same Python code in the browser with [Pyodide](https://pyodide.org). To build and open it locally (needs Node for the pinned packages):

```bash
npm ci
npm run build
npm run serve
```
