# Decisions made while building

Every call made on the team's behalf while the plan was carried out, in order, with what it
costs if it was the wrong call. The plan is `docs/superpowers/plans/2026-11-30-sleigh-and-seek-bot.md`.

- **Setup.** Work on main of a fresh local repo, no worktree. Why: repo is new and empty, user asked for the solution to live in it, a PR would have no base. If wrong: history on main instead of a branch, trivially re-branchable.
- **Setup.** Execute inline without waiting for a plan review or execution choice. Why: user said "do it", is on mobile at a hackathon, session rule is no subagents unless asked. If wrong: user wanted to read the plan first; it is in the repo.
- **Setup.** Hand the user an upload zip right after Task 11 (timing), before tuning. Why: user said they test by uploading. If wrong: an untuned version gets uploaded once.
- **Pre-flight.** Review Focus cited task numbers one off from the task list (written before renumbering). Why: fixed in the plan: RF1, RF2 -> Task 5; RF3 -> Task 9; RF4 -> Tasks 6, 7; RF5 -> Tasks 5, 11. If wrong: none, labels only.
- **Task 2.** Tests import tests/helpers.py, so single files run as 'python3 -m unittest discover -s tests -p <file>' instead of the plan's 'python -m unittest tests.<module>'. If wrong: none, same tests.
- **Task 6.** Apsp uses 1 bit per source plus binary distance planes instead of the plan's 16-bit fields with acc += t*new. Why: the 16-bit version took 7-8 s on 1500-node spatial maps; the compact one takes 0.24 s (grid), 0.42 s (walls), 0.84-1.98 s (spatial). If wrong: none, same interface and tests.
- **Task 6.** The 1.5 s budget is missed on the largest spatial maps (up to ~2 s). Why: accepted because run() is resumable and each draft step has 3.5 s; the goblin's second table (DE) may finish during the first ticks, with DG standing in. If wrong: on a much slower site CPU the first ticks play with the simple policies.
- **Task 7.** Choose_goblin_starts and choose_roadblocks take (deadline, rng) and DG is a Rows object (table when finished, single-source searches until then) rather than the plan's bare table. Why: so the draft never waits on an unfinished table. If wrong: none, callers updated.
- **Task 7.** Starts begin from a far corner (farthest-point) and are then refined by moving each goblin to the middle of its area, instead of starting from the min-eccentricity node. Why: plain farthest-point gave radius ~19 on a 20x20 grid, refinement gives ~10. If wrong: none.
- **Task 7.** Roadblock candidates are screened with the distance table (around through a neighbour) instead of a depth-8 search per road, and roadblocks are skipped if the table is not finished. Why: the per-road search was too slow next to snow. If wrong: no roadblocks on a very slow machine.
- **Task 7.** Replaced the planned 'ring with a chord' test by 'two blocks joined by a bridge and a long way round'. Why: on the ring every road has the same detour, so the expected answer was not determined. If wrong: none.
- **Task 8.** Plan_loadout takes the Rows object D (not a rows_for function) and choose_elf_starts takes a deadline. Why: same reason as Task 7. If wrong: none.
- **Task 8.** Two planned tests were mis-specified and were rewritten, behaviour unchanged: (a) 'groups about even' built gift ids that collided, now asserts the 15% cap directly; (b) 'goblins in one corner send the elf to the far half' assumed far is best, but a start nearer the goblins that sweeps away from them delivers more gifts for certain, so the test now compares sure deliveries against five obvious starts. If wrong: none.
- **Task 9.** The elf's time constants are in 'steps' of the map's own scale (lower-quartile walk between neighbouring houses) instead of fixed ticks: gamma = 0.5 ** (1 / (10 * scale)), detour worth 3 steps per catch. Why: with fixed ticks the elf stood still on spatial maps (13-tick roads) and lost 13 gifts to a trailing pack. If wrong: retune HALF_LIFE and DETOUR_STEPS.
- **Task 9.** A route's value also pays for the risk of leaving its last house (EXIT_WEIGHT 0.6), and standing still or committing to a road longer than 1 tick counts every goblin that can make it as a certain catch. Why: the plan's chain ignored dead ends and long-road commitment. If wrong: elf too timid; EXIT_WEIGHT is tunable.
- **Task 9.** LAMBDA starts at 0.6 not 1.0, falls while the elf only dodges (STALL_STEPS) and near t_max (ENDGAME_STEPS). Why: an elf that never trades delivers nothing. If wrong: retune.
- **Task 9.** Replaced the planned test 'does not step onto a node a free goblin reaches in the same tick' by 'goes round the side no goblin can reach' and 'keeps moving with a goblin two ticks behind'. Why: same rule, clearer scenarios; the 'goblins never come' test now strands the goblin on a roadless tile because the starter goblin wanders. If wrong: none.
- **Setup.** The user created rajmunddongo/elfos2; work moved from the local scratch repo to its clone at /home/claude/elfos2 (same commits), pushed to main. If wrong: none.
- **Task 10.** Goblins that would take the step another goblin already took lose SAME_NODE (0.4) of gain. Why: with one-step look-ahead two goblins on one node otherwise always move identically. If wrong: goblins hang back in corridors; tunable.
- **Task 10.** The planned test 'adjacent over a 3-tick road does not count as a sure catch' is covered by MeetPlanTest plus the rule-1 condition (road of exactly 1 tick) rather than a behaviour test. Why: the coverage move may legitimately pick that road. If wrong: none.
- **Task 10.** An elf is treated as empty after 2 catches in a row that took nothing, and un-marked when it is seen delivering or when every elf looks empty while gifts are still carried. Why: guards against a wrong reading of the catch rule. If wrong: an elf ignored for a few ticks.
- **Task 11.** The timing test caught a late move: Apsp unpacked the finished table in one ~85 ms call when the table finished during a tick. Why: unpacking is now resumable (8 rows per deadline check), with its own regression test in test_bot_dist. If wrong: none.
- **Task 11.** Main() disables the cyclic garbage collector. Why: per-move code builds no reference cycles and a collector pause could cost a move. If wrong: slow memory growth over a half (bounded by t_max).
- **Task 11.** Task 13's zip tool and its test were pulled forward so the user can upload now (README still in Task 13). If wrong: none.
- **Task 12.** Goblins take away a standing elf's next steps when within 3 ticks (_corner), and weigh the whole map through samples (COVER_NEAR 100 + COVER_FAR 140, COVER_POWER 0.5) instead of the 160 nearest nodes. Why: measured on seeds 0-11: greedy elf 38.0% -> 34.3%, own elf 57.1% -> 54.0%. If wrong: revert constants.
- **Task 12.** Elf constants from sweeps on seeds 0-11 (elf vs chasing goblins / vs own goblins): DETOUR_STEPS 3 -> 6, HALF_LIFE 10 -> 14, EXIT_WEIGHT 0.6 -> 0.3 moved 75.3%/55.0% to 78.2%/59.0%; LAMBDA 0.6, P_LATE 0.5, CHAIN_LEN 5 and all goblin constants stayed (no alternative won on both columns). If wrong: overfit to 12 local maps.
- **Task 12.** A catch of a gift for a hard house costs HARD_VALUE 0.6, and a chain checks by carry order whether its target survives the expected catches. Why: sweep was a wash (0.35..1.0 within noise), kept at 0.6. If wrong: none measurable.
- **Task 12.** Slow tiles stay empty and heading-weighted coverage was not tried. Why: the user asked for a version to submit now. If wrong: unexplored gains; both listed in the README as next steps.
- **Task 12.** Sent the user zips before the task was closed (v1 after Task 11, v2 with these constants) at their request. If wrong: none.
- **Task 12.** Added a per-move time guard (elves fall back to the nearest house, goblins to closing in, once 55 ms are used) with a test per side. Why: the worst goblin move measured 39 ms on this machine and the site's CPU is unknown. If wrong: none.

## Review

The final check was a self-review by the author plus a fuzz run (720 damaged observations
and 450 damaged draft messages: no exception escaped, every reply was well formed), the test
suite on Python 3.11 and 3.13, and a Python 3.10 syntax check. No independent reviewer read
the code.
