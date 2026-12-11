# PolliCheck evaluation results

All data sets are small and synthetic (written by the team), so these figures describe the prototype on
these cases only and are not a general accuracy claim.

## Intent recognition

76 held-out utterances over 19 intents: accuracy **0.934**, macro F1 **0.933**.

| Intent | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| affirm | 1.0 | 0.667 | 0.8 | 3 |
| cancel | 1.0 | 1.0 | 1.0 | 3 |
| check_duplicates | 1.0 | 1.0 | 1.0 | 4 |
| correct | 1.0 | 0.75 | 0.857 | 4 |
| delete_request | 1.0 | 1.0 | 1.0 | 4 |
| deny | 1.0 | 1.0 | 1.0 | 2 |
| export_data | 1.0 | 1.0 | 1.0 | 4 |
| goodbye | 1.0 | 1.0 | 1.0 | 2 |
| greet | 1.0 | 1.0 | 1.0 | 4 |
| help | 1.0 | 1.0 | 1.0 | 4 |
| inform | 0.6 | 0.75 | 0.667 | 4 |
| list_sightings | 1.0 | 1.0 | 1.0 | 5 |
| observer_info | 1.0 | 1.0 | 1.0 | 3 |
| out_of_scope | 1.0 | 0.8 | 0.889 | 5 |
| report_sighting | 1.0 | 0.9 | 0.947 | 10 |
| review_decision | 1.0 | 1.0 | 1.0 | 4 |
| species_info | 1.0 | 1.0 | 1.0 | 4 |
| unknown | 0.4 | 1.0 | 0.571 | 2 |
| verify_sighting | 1.0 | 1.0 | 1.0 | 5 |

Misclassified utterances:

* "there were 2 hummingbird hawk moths at Shimla today": expected report_sighting, got inform
* "write me a poem about bees": expected out_of_scope, got inform
* "yep, looks good": expected affirm, got unknown
* "actually it was 7": expected correct, got unknown
* "last Tuesday morning": expected inform, got unknown

## Verification

26 labelled cases: category accuracy **0.923**, flag accuracy **0.923**.

| Target | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| duplicate | 1.0 | 1.0 | 1.0 | 5 |
| implausible | 1.0 | 0.857 | 0.923 | 7 |
| flagged | 1.0 | 0.857 | 0.923 | 14 |

| Case | Gold | Predicted | Verdict | Score | Note |
|---|---|---|---|---|---|
| V01 | plausible | plausible | PLAUSIBLE | 1.0 | common bee, in season, own region |
| V02 | plausible | plausible | PLAUSIBLE | 0.96 | giant honey bee colony, no photo, experienced observer |
| V03 | plausible | plausible | PLAUSIBLE | 0.98 | plain tiger at 1800 m in October |
| V04 | plausible | plausible | PLAUSIBLE | 1.0 | winter hawk moth in Pune |
| V05 | plausible | plausible | PLAUSIBLE | 0.93 | carpenter bee in November |
| V06 | plausible | plausible | PLAUSIBLE | 0.96 | lime butterfly at Munnar tea margins |
| V07 | plausible | plausible | PLAUSIBLE | 1.0 | rare birdwing with a photo, expert observer |
| V08 | plausible | plausible | PLAUSIBLE | 1.0 | cliff honey bee at Kufri in June with photo |
| V09 | plausible | plausible | PLAUSIBLE | 0.83 | novice observer, common species, nothing unusual |
| V10 | implausible | implausible | IMPLAUSIBLE | 0.0 | Himalayan species in Pune in January |
| V11 | implausible | implausible | IMPLAUSIBLE | 0.42 | Himalayan bumblebee in Bengaluru |
| V12 | implausible | implausible | IMPLAUSIBLE | 0.59 | birdwing in March, far out of season |
| V13 | implausible | implausible | IMPLAUSIBLE | 0.51 | 500 solitary carpenter bees in one survey |
| V14 | implausible | implausible | IMPLAUSIBLE | 0.43 | giant honey bee in Shimla |
| V15 | implausible | implausible | IMPLAUSIBLE | 0.59 | 1000 plain tigers on one transect |
| V16 | implausible | plausible | PLAUSIBLE | 0.79 | hard case: 900 Asian honey bees is beyond a realistic transect count but under the 5x rule |
| V17 | duplicate | duplicate | LIKELY_DUPLICATE | 0.56 | same observer, same site, 5 minutes later |
| V18 | duplicate | duplicate | LIKELY_DUPLICATE | 0.53 | same observer re-submits the same butterflies |
| V19 | duplicate | duplicate | NEEDS_REVIEW | 0.71 | two observers on the same transect, 30 minutes apart (double count) |
| V20 | duplicate | duplicate | NEEDS_REVIEW | 0.88 | adjacent transects 0.43 km apart, 20 minutes apart |
| V21 | duplicate | duplicate | LIKELY_DUPLICATE | 0.57 | same observer, same day, time missing on the new record |
| V22 | plausible | plausible | PLAUSIBLE | 0.98 | same observer at a different site 3.9 km away |
| V23 | plausible | plausible | PLAUSIBLE | 1.0 | same observer repeats the transect five hours later |
| V24 | plausible | plausible | PLAUSIBLE | 1.0 | the earlier matching record was rejected, so it must be ignored |
| V25 | review | review | NEEDS_REVIEW | 0.83 | rare birdwing in season but without evidence |
| V26 | review | plausible | PLAUSIBLE | 0.71 | hard case: plausible species but observed at 02:00, far outside activity hours |

## Latency

3 runs of 200 chat turns each, fresh database per run (in-process HTTP (Starlette TestClient), SQLite on local disk, single user, batch size 1).

| Measure | p50 ms | p95 ms | max ms |
|---|---|---|---|
| Server processing, all runs | 20.9 | 86.9 | 265.9 |
| HTTP round trip, all runs | 26.7 | 91.8 | 272.4 |
| Server processing, run 1 | 18.9 | 84.6 | 97.1 |
| Server processing, run 2 | 22.7 | 91.4 | 115.4 |
| Server processing, run 3 | 20.9 | 92.4 | 265.9 |

## Demo transcripts

6 scenarios, 46 turns, 7 reports saved. Action labels: FAILED 1, PENDING_APPROVAL 5, SIMULATED 5, SUCCESS 15.
