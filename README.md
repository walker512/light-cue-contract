# Light Cue Contract

Preflight a proposed multi-screen program before reserving a playback slot.
Validate asset trim, availability, layer ownership and aggregate resource
budgets across *all* simultaneous cues rather than reviewing one cue at a time.

```sh
python cue.py demo.json
python -m unittest -v
```

Python 3.10+, standard library only. The fixture is fictional. Exit 0 means
all declared constraints passed; 1 means one or more failed; 2 means invalid
input and no report. The report carries the exact input SHA-256, the sorted
cue/screen interval index, problem intervals and bounded witness lists.

## Data contract

- `length_ms` bounds the show. All intervals use integer milliseconds and are
  start-inclusive, end-exclusive. Adjacent availability windows are continuous.
  Empty availability means unavailable.
- A screen has its own budget and constraints, and the show has an aggregate
  budget. Costs are user-declared abstract scheduler units, **not electricity,
  brightness, heat or physical limits**. Different nominated layers can play
  in parallel but still count toward the same resource budget.
- The same screen/layer may not overlap. Use a separately costed layer if your
  external renderer supports intentional composition. An asset's `in_ms` plus
  the cue duration must fit inside its declared asset duration.
- The input is limited to 1 MiB, 48 screens, 500 assets and 2,000 cues. The
  report caps detailed findings at 2,000 and witness IDs per finding at 24;
  truncation is explicit and never flips a blocked result to pass.

## What this proves

For the included example, moving the late banner onto the first cue
without changing any individual asset creates a screen budget and aggregate
budget conflict. The sweep is also compared to an independent millisecond
grid on 60 small fixed-seed synthetic schedules.

[xLights](https://www.xlights.org/) creates and plays lighting shows.
Light Cue Contract does not replace a sequencer or claim it outperforms one:
it checks a small explicit planning contract without programming hardware.
No DMX, control messages, network, rendering, brightness/safety assessment,
or venue certification. The source of media duration/availability is the caller.

MIT · walker512.
