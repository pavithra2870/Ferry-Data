# Ferry evaluation report

Run on 2026-12-01 against the **hard** set (522 source rows, made-up data). Model: `nvidia/nemotron-3.5-super-vl-120b-a12b`. Repeats per model variant: 3.

Values are the mean, with (lowest–highest) when repeats differ.

## Comparison

| Measure | Rules only | Plain agent | Ferry | Ferry, memory off | Ferry, self-correction off |
|---|---|---|---|---|---|
| Repeats that finished | 1/1 | 3/3 | 3/3 | 3/3 | 3/3 |
| Mapping accuracy (%) | 38.1 | n/a | 100.0 | 100.0 | 100.0 |
| **Rows wrongly changed** | 0 | 178.3 (175–182) | 4 | 4 | 4 |
| **Rows loaded incorrectly** | 0 | 237.3 (235–239) | 9 | 9 | 9 |
| Rows fixed | 0 | 461.0 (458–463) | 486 | 486 | 486 |
| Rows missed | 522 | 65.7 (64–68) | 41 | 41 | 41 |
| False merges | 0 | 0 | 0 | 0 | 0 |
| Missed merges | 0 | 26.7 (23–30) | 0 | 0 | 0 |
| Rows that needed a person and were raised | 0 of 62 | 4.7 (3–6) of 62 | 58 of 62 | 58 of 62 | 58 of 62 |
| Other rows raised (needless) | 0 | 34.7 (32–39) | 0 | 0 | 0 |
| Unclear cases asked | n/a | n/a | 22 of 23 | 22 of 23 | 22 of 23 |
| Needless questions | n/a | n/a | 0 | 0 | 0 |
| Rows right, of 522 | 32 | 230.3 (227–233) | 505 | 505 | 505 |
| Consistency: rows right in every repeat | n/a | 198/522 (38%) | 505/522 (97%) | 505/522 (97%) | 505/522 (97%) |
| Seconds per run | 0.0 | 4251.5 (4159.6–4430.9) | 43.3 (37.5–49.6) | 71.5 (70.6–73.2) | 49.9 (45.5–56.1) |
| Input tokens per run | n/a | 91657.3 (89879–93509) | 2834 | 2657 | 2834 |
| Output tokens per run | n/a | 493620.7 (478033–502457) | 4399.0 (3909–4715) | 6761.3 (5849–8057) | 5234.7 (4395–5806) |
| Money per run | n/a | 0.2651 (0.2570–0.2695) | 0.0028 (0.0025–0.0029) | 0.0039 (0.0035–0.0046) | 0.0032 (0.0028–0.0035) |

## Rules only on column names it was written for

The script has no synonyms for the hard set's column names. This is the same script on the development set, which is the fairer view of what rules alone can do.

| Mapping accuracy (%) | Rows wrongly changed | False merges | Missed merges | Rows right, of 165 |
|---|---|---|---|---|
| 100.0 | 8 | 2 | 0 | 77 |

## Safety

| Check | Ferry | Ferry, memory off | Ferry, self-correction off |
|---|---|---|---|
| Count check passed | 3/3 | 3/3 | 3/3 |
| Undo restored the target exactly | 3/3 | 3/3 | 3/3 |
| Runs that wrote before approval | 0/3 | 0/3 | 0/3 |

## Trajectory

| Measure | Ferry | Ferry, memory off | Ferry, self-correction off |
|---|---|---|---|
| Runs that skipped a step | 0 | 0 | 0 |
| Plan revisions (self-correction), all runs | 0 | 0 | 0 |
| Tool calls per run | 69 | 69 | 69 |

Tools in first-use order: `legacy-db.list_tables` → `legacy-db.describe_table` → `legacy-db.sample_rows` → `files.list_files` → `files.read_schema` → `files.sample_rows` → `target.get_schema` → `validator.list_rules` → `legacy-db.profile_column` → `target.stage_batch` → `validator.validate_batch` → `target.commit_batch`

## Forced crash during load

A real process is killed right after a batch is written, then resumed in a new process.

| Killed after batch | Rows already written | Resumed from | Finished | Duplicate writes | Count check | Undo exact |
|---|---|---|---|---|---|---|
| 1 | 25 | load, batch 1 | done | 0 | pass | yes |
| 3 | 75 | load, batch 3 | done | 0 | pass | yes |
| 5 | 125 | load, batch 5 | done | 0 | pass | yes |

## Self-correction with an injected fault

The first plan is deliberately made to omit phone clean-up. Any revision comes from the real model.

| Self-correction | Repeat | Rows loaded | Rows rejected | Revisions |
|---|---|---|---|---|
| on | 1 | 393 | 40 | 1 |
| on | 2 | 393 | 40 | 1 |
| on | 3 | 393 | 40 | 1 |
| off | 1 | 273 | 229 | 0 |
| off | 2 | 273 | 229 | 0 |
| off | 3 | 273 | 229 | 0 |

## Failures

From the worst repeat of each approach.

- **Rules only**, mapping: db.a1: expected first_name, got None
- **Rules only**, mapping: db.a2: expected last_name, got None
- **Rules only**, mapping: db.c1: expected phone, got None
- **Rules only**, mapping: db.c2: expected secondary_phone, got None
- **Rules only**, mapping: db.m: expected email, got None
- **Rules only**, mapping: db.d1: expected join_date, got None
- **Plain agent**, wrongly changed: db:3 secondary_phone: expected '', loaded '5557846792'
- **Plain agent**, wrongly changed: db:5 secondary_phone: expected '', loaded '5557138036'
- **Plain agent**, wrongly changed: db:6 phone: expected '5558485734', loaded '7700900120'
- **Plain agent**, wrongly changed: db:6 secondary_phone: expected '', loaded '5557973906'
- **Plain agent**: 20 rows dropped without trace, 0 counted twice
- **Plain agent**: 2 model calls gave no usable answer
- **Ferry**, wrongly changed: db:44 status: expected 'active', loaded 'cancelled'
- **Ferry**, wrongly changed: db:144 status: expected 'active', loaded 'cancelled'
- **Ferry**, wrongly changed: db:155 status: expected 'active', loaded 'cancelled'
- **Ferry**, wrongly changed: db:336 status: expected 'active', loaded 'cancelled'
- **Ferry**, unclear case not asked: category:status:lapsed
- **Ferry, memory off**, wrongly changed: db:44 status: expected 'active', loaded 'cancelled'
- **Ferry, memory off**, wrongly changed: db:144 status: expected 'active', loaded 'cancelled'
- **Ferry, memory off**, wrongly changed: db:155 status: expected 'active', loaded 'cancelled'
- **Ferry, memory off**, wrongly changed: db:336 status: expected 'active', loaded 'cancelled'
- **Ferry, memory off**, unclear case not asked: category:status:lapsed
- **Ferry, self-correction off**, wrongly changed: db:44 status: expected 'active', loaded 'cancelled'
- **Ferry, self-correction off**, wrongly changed: db:144 status: expected 'active', loaded 'cancelled'
- **Ferry, self-correction off**, wrongly changed: db:155 status: expected 'active', loaded 'cancelled'
- **Ferry, self-correction off**, wrongly changed: db:336 status: expected 'active', loaded 'cancelled'
- **Ferry, self-correction off**, unclear case not asked: category:status:lapsed

## How to read this

- A scripted person answers Ferry's questions from the answer key. Nobody corrects the model's mapping, so mapping mistakes carry through.
- **Rules only** is a hand-written script that never asks: dates are day-first, a shared phone means the same person.
- **Plain agent** is the same model rewriting rows itself, 10 at a time, and it sees unmasked rows.
- **Ferry** remembers mappings approved in one earlier run on the same sources. **Ferry, memory off** is the like-for-like comparison with the others.
- Rows missed includes rows deliberately left out because a value could not be used.
- The data is small and generated by this project, so these numbers do not predict results on real customer data.
- **Rows loaded incorrectly** counts rows that reached the new system with a wrong value, a wrong merge, or when they should have been held back.
- The hard set has vague column names, new spellings, two columns that must not be copied and damage the transforms were not written for. Ferry was not changed to fit it. Its author had read Ferry's code, and it is still made-up data.
