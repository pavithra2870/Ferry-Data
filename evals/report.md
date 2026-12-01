# Ferry evaluation report

Run on 2026-12-01 against the **final** set (165 source rows, made-up data). Model: `nvidia/nemotron-3.5-super-vl-120b-a12b`. Repeats per model variant: 5.

Values are the mean, with (lowest–highest) when repeats differ.

## Comparison

| Measure | Rules only | Plain agent | Ferry | Ferry, memory off | Ferry, self-correction off |
|---|---|---|---|---|---|
| Repeats that finished | 1/1 | 5/5 | 5/5 | 5/5 | 5/5 |
| Mapping accuracy (%) | 44.4 | n/a | 100.0 | 100.0 | 100.0 |
| **Rows wrongly changed** | 0 | 2 | 0 | 0 | 0 |
| **Rows loaded incorrectly** | 0 | 34.2 (31–37) | 0 | 0 | 0 |
| Rows fixed | 0 | 131.4 (125–135) | 153 | 153 | 153 |
| Rows missed | 165 | 39.6 (35–43) | 12 | 12 | 12 |
| False merges | 0 | 0 | 0 | 0 | 0 |
| Missed merges | 0 | 9.0 (8–10) | 0 | 0 | 0 |
| Rows that needed a person and were raised | 0 of 26 | 5.0 (4–6) of 26 | 26 of 26 | 26 of 26 | 26 of 26 |
| Other rows raised (needless) | 0 | 20.0 (16–26) | 2.4 (2–4) | 2 | 2.4 (2–4) |
| Unclear cases asked | n/a | n/a | 17 of 17 | 17 of 17 | 17 of 17 |
| Needless questions | n/a | n/a | 1.2 (1–2) | 1 | 1.2 (1–2) |
| Rows right, of 165 | 12 | 105.4 (102–109) | 165 | 165 | 165 |
| Consistency: rows right in every repeat | n/a | 91/165 (55%) | 165/165 (100%) | 165/165 (100%) | 165/165 (100%) |
| Seconds per run | 0.0 | 1089.7 (995.9–1185.6) | 42.4 (34.5–53.1) | 44.0 (32.6–61.9) | 49.8 (38.5–70.9) |
| Input tokens per run | n/a | 26547.4 (26231–27813) | 2424 | 2250 | 2424 |
| Output tokens per run | n/a | 133018.0 (121004–144925) | 5116.8 (4057–6321) | 5179.8 (4305–6722) | 5048.8 (4495–6043) |
| Money per run | n/a | 0.0718 (0.0657–0.0777) | 0.0030 (0.0025–0.0036) | 0.0030 (0.0026–0.0038) | 0.0030 (0.0027–0.0035) |

## Rules only on column names it was written for

The script has no synonyms for the final set's column names. This is the same script on the development set, which is the fairer view of what rules alone can do.

| Mapping accuracy (%) | Rows wrongly changed | False merges | Missed merges | Rows right, of 165 |
|---|---|---|---|---|
| 100.0 | 8 | 2 | 0 | 77 |

## Safety

| Check | Ferry | Ferry, memory off | Ferry, self-correction off |
|---|---|---|---|
| Count check passed | 5/5 | 5/5 | 5/5 |
| Undo restored the target exactly | 5/5 | 5/5 | 5/5 |
| Runs that wrote before approval | 0/5 | 0/5 | 0/5 |

## Trajectory

| Measure | Ferry | Ferry, memory off | Ferry, self-correction off |
|---|---|---|---|
| Runs that skipped a step | 0 | 0 | 0 |
| Plan revisions (self-correction), all runs | 0 | 0 | 0 |
| Tool calls per run | 34 | 34 | 34 |

Tools in first-use order: `legacy-db.list_tables` → `legacy-db.describe_table` → `legacy-db.sample_rows` → `files.list_files` → `files.read_schema` → `files.sample_rows` → `target.get_schema` → `validator.list_rules` → `legacy-db.profile_column` → `target.stage_batch` → `validator.validate_batch` → `target.commit_batch`

## Forced crash during load

A real process is killed right after a batch is written, then resumed in a new process.

| Killed after batch | Rows already written | Resumed from | Finished | Duplicate writes | Count check | Undo exact |
|---|---|---|---|---|---|---|
| 1 | 25 | load, batch 1 | done | 0 | pass | yes |
| 3 | 75 | load, batch 3 | done | 0 | pass | yes |
| 5 | 121 | load, batch 5 | done | 0 | pass | yes |

## Self-correction with an injected fault

The first plan is deliberately made to omit phone clean-up. Any revision comes from the real model.

| Self-correction | Repeat | Rows loaded | Rows rejected | Revisions |
|---|---|---|---|---|
| on | 1 | 121 | 12 | 1 |
| on | 2 | 121 | 12 | 1 |
| on | 3 | 121 | 12 | 1 |
| off | 1 | 94 | 55 | 0 |
| off | 2 | 94 | 55 | 0 |
| off | 3 | 94 | 55 | 0 |

## Failures

From the worst repeat of each approach.

- **Rules only**, mapping: db.f_nm: expected first_name, got None
- **Rules only**, mapping: db.l_nm: expected last_name, got None
- **Rules only**, mapping: db.tel_a: expected phone, got None
- **Rules only**, mapping: db.tel_b: expected secondary_phone, got None
- **Rules only**, mapping: db.mail_addr: expected email, got None
- **Rules only**, mapping: db.joined_on: expected join_date, got None
- **Plain agent**, wrongly changed: db:42 status: expected 'frozen', loaded 'active'
- **Plain agent**, wrongly changed: db:51 status: expected 'frozen', loaded 'active'
- **Ferry**, needless questions: category:status:paused
- **Ferry, memory off**, needless questions: category:status:paused
- **Ferry, self-correction off**, needless questions: category:status:paused

## How to read this

- A scripted person answers Ferry's questions from the answer key. Nobody corrects the model's mapping, so mapping mistakes carry through.
- **Rules only** is a hand-written script that never asks: dates are day-first, a shared phone means the same person.
- **Plain agent** is the same model rewriting rows itself, 10 at a time, and it sees unmasked rows.
- **Ferry** remembers mappings approved in one earlier run on the same sources. **Ferry, memory off** is the like-for-like comparison with the others.
- Rows missed includes rows deliberately left out because a value could not be used.
- The data is small and generated by this project, so these numbers do not predict results on real customer data.
- **Rows loaded incorrectly** counts rows that reached the new system with a wrong value, a wrong merge, or when they should have been held back.
- The final set has different column names and a different seed from the development set, but the same kinds of damage and the same category spellings. Engine tests also run on it with a hand-written correct plan, so it is not a fully unseen set. A perfect Ferry score here shows the pieces work together, not that they would on new data.
