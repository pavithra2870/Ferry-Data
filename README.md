# Ferry: legacy data onboarding agent

Ferry moves a gym's messy member data from an old database and a front-desk CSV into a new system.
It never guesses silently, never writes without approval, and every load can be undone.

The model **decides rules**; plain code **applies them**. The model proposes column mappings and
transforms from the schema and a few masked sample values. It never rewrites rows.

![Ferry's pipeline: code reads the data, AI proposes rules, you check the mapping and answer questions, code does a dry run, you approve, code loads and checks the counts](figures/pipeline.svg)

## Screens

**Check what each old word will become**

![Value matches table, with unknown words marked "Will ask you"](figures/screenshots/value-matches.png)

**Answer unclear cases one at a time**

![Question card: same phone, different names, one person or two?](figures/screenshots/question.png)

**Preview, then approve**

![Dry run with counts, an Approve load button and a before and after table](figures/screenshots/dry-run.png)

## Results

Model: `nvidia/nemotron-3.5-super-vl-120b-a12b`. All data is made up. Measured 2026-12-01.

- **Final set:** 165 source rows. Column names differ from the development data.
- **Hard set:** 522 source rows with vague column names, new status and plan spellings, two columns that must not be
  copied and damage the transforms were not written for.

On the hard set Ferry got **97% of rows right against 44%** for the same model rewriting rows itself, in about
**1 minute instead of 71**, at about **1/68 of the estimated cost**.

### Comparison

Three approaches: a hand-written rules script, a plain agent (the model rewrites rows itself) and Ferry (memory off,
so it starts from the same place). Model runs are means of 5 repeats (final) and 3 (hard). Measured before the two
changes described under "Latest Ferry runs".

| Measure | Final: rules | Final: plain agent | Final: Ferry | Hard: rules | Hard: plain agent | Hard: Ferry |
|---|---|---|---|---|---|---|
| Rows right | 12 of 165 | 105 of 165 | **165 of 165** | 32 of 522 | 230 of 522 | **505 of 522** |
| Mapping accuracy | 44% | not measured | 100% | 38% | not measured | 100% |
| Rows wrongly changed | 0 | 2 | **0** | 0 | 178 | **4** |
| Rows loaded incorrectly | 0 | 34 | **0** | 0 | 237 | **9** |
| False merges | 0 | 0 | 0 | 0 | 0 | 0 |
| Missed merges | 0 | 9 | 0 | 0 | 27 | 0 |
| Rows needing a person that were raised | 0 of 26 | 5 of 26 | **26 of 26** | 0 of 62 | 5 of 62 | **58 of 62** |
| Unclear cases asked | never asks | never asks | 17 of 17 | never asks | never asks | 22 of 23 |
| Rows right in every repeat | | 55% | 100% | | 38% | 97% |
| Seconds per run | under 1 | 1090 | **44** | under 1 | 4252 | **72** |
| Tokens per run, in + out | none | 160,000 | 7,400 | none | 585,000 | 9,400 |
| Estimated cost per run | none | $0.072 | **$0.003** | none | $0.265 | **$0.004** |

The rules script loads almost nothing here because it has no synonyms for these column names. On the names it was
written for it gets 77 of 165 rows right, wrongly changes 8 and makes 2 false merges.

**Ferry's 17 failed rows on the hard set** (the same in every repeat):

- 4 rows with the unknown status "Lapsed" were loaded as cancelled without a question. Fixed since.
- 5 two-word first names in a full-name column were split at the first space and loaded wrong. Still open.
- 8 join dates written like `March 5, 2024` or `2024/03/05` were not read; those members were held back. Still open.

### Latest Ferry runs

Two changes came after the comparison: every status and plan word match is now listed for you to check, and the
second phone now comes only from your mapping. Ferry alone was run again, with and without memory.

| Measure | Final (10 runs) | Hard (6 runs) |
|---|---|---|
| Rows right | 165 of 165 in every run | 509 of 522 in 5 runs, **247 in 1 run** |
| Rows wrongly changed | 0 | 0 in 5 runs, **187 in 1 run** |
| Rows needing a person that were raised | 26 of 26 | 62 of 62 |
| Needless questions | 1 or 2 | 0 |
| Seconds per run | 24 to 57 | 41 to 88 |

- **The bad run:** the model mapped the emergency contact column as the second phone and the mapping was confirmed
  unchanged, so emergency numbers were loaded. Only the person checking the mapping can catch this.
- **"Lapsed":** the model still guessed its meaning in 5 of the 6 hard runs. It was caught because the scripted
  person set it to "Not sure, ask me" in the new list. Unchecked, the guess would be loaded.
- The hard set is no longer unseen for these runs, since the changes came from what it showed.

### Crash, undo and approval

| Check | Result |
|---|---|
| Process killed after batch 1, 3 and 5, then resumed (both sets) | 0 duplicate writes, count check passed |
| Undo after those runs and after every Ferry run | Target restored exactly |
| Writes before approval | 0 |
| Skipped steps | 0 |

### Self-correction and memory

- Self-correction never triggered in normal runs. With a deliberately broken first plan it loaded 121 rows against
  94 without it (final), and 393 against 273 (hard).
- Memory made no difference to accuracy in the comparison.

### Read these with care

All data was made by this project, so none of this predicts results on a real gym's data. The final set differs from
the development set in column names and seed, not in kinds of damage, so a perfect score there only shows the pieces
work together. The hard set is the better guide, though its author had read Ferry's code. A scripted person answers
the questions, holds every missing value back and does not correct column mappings. Cost uses assumed token prices
($0.20 in, $0.50 out per million); the model was used through free access. Timings include waiting on that service.
The plain agent was given 10 rows at a time and no validator or question step.

## How a run works

| Step | Who | What happens |
|---|---|---|
| Inspect, profile | code, MCP tools | Schemas, samples, types, blanks, formats, duplicate candidates |
| Map, plan | model | Source to target mapping and transforms from a fixed set, with reason and confidence |
| Mapping review | **you** | Unsure columns first, editable; what each status and plan word will become |
| Questions | **you** | Unclear cases, one card at a time, with real examples |
| Fill the gaps | **you** (and the gym) | One entry per member with a missing or unusable value: fill it in or hold them back |
| Self-correct | model | If many values fail on format, the rules are revised, at most twice, before you are asked to fill anything |
| Dry run | code | Staged and validated; before and after diff; rows left out |
| Approve | **you** | Approve, change the mapping, change answers, or reject |
| Load | code | Batches of 25 through the target's MCP server |
| Count check | code | source rows = loaded + merged + rejected, or the run fails |
| Undo | **you** | Reverses the whole run |

Transforms: `trim`, `parse_date`, `normalise_phone`, `map_category`, `split_name`, merge duplicates.

These always go to a person: day/month order the column cannot settle, one phone with different
names, two possible primary phones, unknown status or plan values, missing required fields,
unreadable phones, dates or emails, disagreement between sources, and business-rule failures such as a
future join date. The model's matches for status and plan words are listed on the mapping screen; set any you
are unsure of to "Not sure, ask me" and it becomes a question.

## Filling gaps

| Problem | What you can do |
|---|---|
| Missing value | Type it, or hold the member back |
| No last name | Also: "they have no last name" (stored blank) |
| Join date in the future | Also: confirm they start later |
| Unreadable phone, date or email | Type the right one, or hold back. Optional fields can be loaded without it |

- Typed values are checked like source values, marked "typed by you" in the dry run, and never sent to the model.
- Only two rules can be set aside, one member at a time: a missing last name and a future join date.
- **Spreadsheet:** download the list as CSV, have the gym fill in the `answer` column (`HOLD BACK`,
  `KEEP AS IS` and `LEAVE BLANK` are understood), and upload it. Ferry shows what it read; nothing is saved
  until you save.
- **Change answers** keeps everything filled in. Any change needs a new approval.

## Downloads after a load

| File | What is in it |
|---|---|
| Left-out rows | Every source row that was not loaded, as the source has it, with the reason |
| Loaded members | Each member written, marked new or updated; after an undo, marked removed or restored |
| Run report | Counts, count check, when the load was approved (and undone) |

They are CSV files. The first two hold personal details unmasked.

## Adding the gym's corrections

On a finished run, send the gym the **corrections sheet**, upload what they fill in, and click **Check these
corrections**. This makes a small follow-up run for just those members.

- It has its own dry run, approval, count check and undo. The original run is not changed.
- The model is not asked again: the original mapping and decisions are reused and cannot be changed there.
- Unusable values are listed and not used. A member with no usable answer stays left out.
- Someone added to the new system in the meantime (same phone and name) shows as an update to review.
- One unfinished follow-up at a time. It is refused if the old data for those rows has changed.
- Only members left out for a missing or unusable value can be corrected this way, not rows left out by an
  answer you gave or by a clash between duplicates.

## Safety

- **No double writes.** Each batch has a key made of run id, batch number and content hash. A batch is
  written in one transaction and a repeat is refused.
- **Resume.** State is checkpointed after every step. A killed run continues from the last finished one.
- **Approval.** A signed token covers the run, the plan hash and the exact staged rows. If any of
  them changes, the target refuses to write. The model never sees the signing secret.
- **Undo.** Every write records the run and the earlier values. Undo refuses to overwrite a later change.
- **Privacy.** Phone numbers and email addresses are masked in prompts and traces.
- **Untrusted data.** Row text is passed to the model as data. Whatever the model replies, code only
  accepts known fields, known transforms and allowed category values.
- **Limits.** 200 steps, 2 revisions and 200,000 model tokens per run.

## Built with

Python, FastAPI, Pydantic, LangGraph, the official MCP Python SDK (four servers: old database, files, validator,
target), SQLite, Langfuse, React and Vite.

## Limits

**Scope**
- One database table and one CSV, one entity (members), one target. No payments, API source or second customer.
- No user accounts. The API listens on this machine only; do not expose it.

**Data handling**
- The target matches existing members on phone plus full name. A load can overwrite newer values already
  in the new system with older source values. The dry run shows each such change before you approve.
- The diff reflects the target at dry-run time. Changes made there between dry run and load are not rechecked.
- A name is split at the first space, so multi-part given names need a manual check.
- The model can match an unfamiliar status or plan word to an allowed one. Ferry cannot tell that from a sure
  match: it relies on you reading the value matches before confirming the mapping.
- Duplicate rows inside one source that disagree are left out without a question.
- Only a main and a second phone are kept. The second comes from your mapping: a column set to "Do not copy" is
  used only if you pick it as the main phone.
- The model sometimes maps an emergency contact column as the second phone (2 of 21 Ferry runs on the hard set).
  If you confirm that, those numbers are loaded: in one such run 187 rows were wrongly changed. Check the phone
  columns on the mapping screen.
- Phone numbers must be 10 digits, optionally with +1. Dates need four-digit years.
- A join date is always required. Without one the member is held back.
- The spreadsheet is CSV only. It holds names and phone numbers unmasked, since the gym needs them.
- A held-back member can be added later with the corrections sheet. A completely new run starts with no gap
  answers.

**Testing**
- The target is a SQLite stand-in, not a real product API.
- Source sampling goes through MCP; applying rules to every row reads the sources directly, read only.
- Test data is small, made up, and written by the same project that is scored on it.
- Langfuse export was checked by reading traces back from a Langfuse Cloud project. Tests never send traces.
  Member names are not masked, only phone numbers and email addresses.
- The UI was walked through in a browser, but not audited for accessibility.

## Run it

You need Python 3.12 or newer and Node 20.19 or newer. No database server and no Docker.

**Set up once**

```bash
py -3.13 -m venv venv
venv\Scripts\pip install -r requirements.txt
copy .env.example .env              # then add your model key
venv\Scripts\python -m ferry.datagen
venv\Scripts\python -m ferry.datagen_hard
```

**Backend** (terminal 1)

```bash
venv\Scripts\python -m ferry.api
```

**Frontend** (terminal 2)

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. On macOS or Linux use `python3 -m venv venv` and `venv/bin/`.

**Tests and evaluation**

| Command | What it does |
|---|---|
| `venv\Scripts\python -m pytest` | Tests. No model calls, no cost. |
| `venv\Scripts\python -m evals.run` | Full evaluation on the final set. Calls the model. |
| `venv\Scripts\python -m evals.run --dataset hard` | The same on the hard set. Calls the model. |
| `venv\Scripts\python -m evals.run --offline` | Baseline and crash checks only. |

**Model and traces**

`FERRY_PROVIDER` selects `nvidia` (default), `groq`, `gemini` or `ollama`; `FERRY_MODEL` overrides the model. Only
NVIDIA has been run. Several keys can be comma separated.

Traces are always saved in SQLite and shown in the activity panel. They are also sent to Langfuse when
`LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are set.
