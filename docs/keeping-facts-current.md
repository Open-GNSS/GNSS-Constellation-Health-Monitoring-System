# Keeping each satellite fact current

How the Almanac keeps a fact current when its sources arrive late, partly, or not at all. The broadcast health flag is
built (rule version 4). The rest is the plan.

## The problem

On 25 Dec 2026, 06:02 UTC, the operating status of 106 satellites rested on the IGS daily file of 22 Dec. That file is
merged once a day. From 16 to 23 Dec our 06:00 UTC run had the file of the day before on 6 of 8 days and the 14:00 run on
one; the file of 23 Dec had not come 30 hours after its day ended (first commit of each day's file in our archive). Even
on time, its newest message is 6 hours old at 06:00 and 22 at 22:00. Newer copies of the same messages were on the same
server, 15 minutes to an hour old. Three GLONASS satellites were shown as not
usable while they were broadcasting healthy.

## The rule

1. **A reading is as old as what it reports**, never as the file it came in: the time the message was sent, the
   notice's start, the orbit record's epoch. Where only a range is known, the earliest time counts, so no reading passes
   for newer than it is: a GPS message is dated 2 hours before its clock reference time.
2. **Each source has an age limit.** Past it, a reading is kept and shown in the trace, but no longer decides.
3. **Among readings within their limit, the written order of authority decides** (`STATUS_RULES`), as before. Between
   two files with the same messages, the satellite's newest message decides.
4. **A late source is not a silent satellite.** When a source cannot be read, its last reading stands with its own
   time, until the limit. Then the next source decides. With none left the status is unknown: we have no data.
5. **One odd message changes nothing.** The next message must agree. (The daily file gives only its last message, so this
   holds for the live files.)

A satellite is called silent only when all four live files (hourly and real-time, today's and yesterday's) were read, the
hourly one heard its constellation at least every 4 hours for 24 hours, and none heard the satellite. The daily file is
not asked then: from 10 to 25 Dec it would have brought back only single "unhealthy" messages of BeiDou-3S IGSO-2S and
M2S and IRNSS-1F. A satellite heard only in unclear words keeps its last reading. A status already sent from a message under 24 hours old stands even then. Once a satellite is
silent, only a message from after that silence began brings it back.

To trace a change: `/v1/trace/<svn>/operating_status` gives every decision, what won, what it beat and why, and the
file, message time and health word behind each.

## What each source can tell us

Measured over 25 Nov to 25 Dec 2026, from the files' own times and the archive's log. "Decides" means it does today.

**Operating status and lifecycle**

| Source | States | Age when read | Late or missing in 30 days | Leaves out | Independent of the operator? | Use |
|---|---|---|---|---|---|---|
| BKG hourly file (`BRDC00WRD_R`) | each satellite's broadcast health | under 1 h, plus the message's own age | never missing; stopped early on 2 days | NVS-01 (I10) from 23 Dec 22:00 to 25 Dec 02:00, which the real-time file heard | no: the satellite's own word | **decides, new**; also the daily check's file on a day IGS posts none |
| BKG real-time file (`BRDC00WRD_S`) | the same | 15 min | never missing; stopped for hours on 14 and 15 Dec | some NavIC satellites | no, same messages | **decides, new** |
| IGS daily file (`BRDC00IGS_R`) | the same | there by our 06:00 run on 6 of 8 days (16 to 23 Dec) | once at 14:00; once not there after 30 h | satellites few stations hear | no, same messages | stands in |
| DLR daily file (`BRDM00DLR_S`) | the same | last rewritten 3 h after the day, up to 7 (BKG's listing; first arrival not measured) | never missing | QZS-6 since 11 Dec, and satellites few stations hear | no, but other stations | not used: older than the hourly file. Checked the replay |
| Galileo status page and NAGUs (GSC) | in service or not, and since when | read each run | none, in the 25 runs since 17 Dec | other constellations | no | decides first for Galileo |
| GPS advisory and NANUs (NAVCEN) | outages and their windows | issued daily | none so far, read since 21 Dec | other constellations | no | decides first for GPS |
| QZSS site and notices page | outages | a new version every 3 days or so | not measured | other constellations | no | **collected, not used** |
| University of Bern's satellite list (CODE) | satellites it leaves out of its orbits, with dates | not measured | not measured | why it left them out | **yes** | not used. Checked the replay for GLONASS |
| News items (535 held) | launches, failures, retirements | hours to days | some source failed in 81 of 441 runs | most short outages | partly | raises a finding for a person, never decides |

**The other facts**

| Fact | Decides today | Also held or free | What is missing |
|---|---|---|---|
| Signal ID | IGS satellite metadata, about every 2 weeks | the GPS and Galileo notices we already read; the broadcast orbit against our orbit records | COSMOS 2434 moved from R13 to R30 on 10 Dec. We learned it on 23 Dec |
| Launch date | IGS metadata and GCAT | Space-Track catalogue; news, within hours | a new satellite waits for the weekly registry job |
| Design life | a person's table, with its source | manufacturers' pages, news | nothing to keep current: it does not change |
| Orbit | CelesTrak, every 2 h (largest gap 49 h); Space-Track for what it lacks | our own fit to the broadcast orbits | 134 of 149 satellites under 2 days old; COSMOS 2460's record is 94 days old |
| Risk | our rules, over the facts above and CelesTrak's catalogue | the collector's copy of CelesTrak | 4 of 25 runs wrote no risk because CelesTrak's catalogue did not answer |

## Replay: 10 to 25 Dec 2026

Both rules over the saved files, at the 46 times the job runs (06:00, 14:00, 22:00 UTC). 22 are real runs. The other 24
gave today's rule the daily file by 06:00 the next day, as it usually comes.

| Constellation | Satellites | Age when published, today: median, longest | New rule: median, longest | Status changes, today | New rule | Readings that differ |
|---|---|---|---|---|---|---|
| GPS | 32 | 16.1 h, 56.1 h | 2.1 h, 2.1 h | 0 | 0 | 0 of 1,472 |
| Galileo | 32 | 14.4 h, 55.2 h | 0.4 h, 2.1 h | 0 | 0 | 0 of 1,472 |
| BeiDou | 40 | 15.1 h, 55.1 h | 1.1 h, 3.1 h | 8 | 2 | 20 of 1,840 |
| GLONASS | 30 | 14.6 h, 54.6 h | 0.6 h, 19.6 h | 18 | 10 | 47 of 1,380 |
| QZSS | 6 | 15.1 h, 55.1 h | 1.1 h, 2.1 h | 4 | 4 | 7 of 276 |
| NavIC | 9 | 16.1 h, 56.1 h | 1.2 h, 10.1 h | 2 | 0 | 3 of 414 |

Broadcast flag only; Galileo's status page still decides first. GPS dates its messages 2 hours ahead, so its 2.1 hours
is the age of a current message.

Every difference, checked against DLR's separate copy, and the Bern list for GLONASS:

| Satellite | When | Today said | New rule says | The check |
|---|---|---|---|---|
| BeiDou-2 IGSO-7 (C10) | 16 Dec 06–14, 17 Dec 06 – 18 Dec 06 | not usable | in service | DLR: healthy |
| BeiDou-3S IGSO-2S, M2S (C56, C58) | 10 Dec, 17 Dec 06 – 18 Dec 06 | not usable | no data | DLR did not hear them |
| IRNSS-1F (I06) | 11 Dec | not usable | no data | DLR heard one message, healthy |
| QZS-4 (J03) | 21 Dec 14–22 | in service | not usable | DLR: unhealthy |
| QZS-4 (J03) | 22 Dec | not usable | in service | DLR: one signal flagged, the rest healthy |
| QZS-6 (J08) | 14 Dec 22, 16 Dec 22 | one run late | on time | not checked: DLR has not carried it since 11 Dec |
| COSMOS 2485 (R02) | 20 Dec, 22 Dec 06 – 25 Dec 06 | not usable | in service | DLR: never the "do not use" bit. Not on the Bern list |
| COSMOS 2584 (R06) | 11 Dec, 16 Dec, 23 Dec 06 – 25 Dec 06 | not usable | in service | DLR: never the "do not use" bit |
| COSMOS 2584 (R06) | 22 Dec 22 | in service | not usable | DLR: unhealthy. On the Bern list for 22 and 23 Dec |
| COSMOS 2569 (R08) | 11 Dec, 13 Dec, 25 Dec 06 | not usable | in service | DLR: never the "do not use" bit |
| COSMOS 2569 (R08) | 22 Dec | in service | not usable | DLR: unhealthy |
| COSMOS 2514 (R17) | 15 Dec | in service | no data | DLR last heard it 14 Dec 02:45 |
| COSMOS 2514 (R17) | 16 Dec 14–22, 22 Dec | one day late | on time | DLR agrees with the new rule |
| COSMOS 2434 (R30) | 10 Dec 06–14 | in service | not usable | DLR: unhealthy |

No false change was found under the new rule. Two cautions: DLR's copy comes from other stations but carries the same
satellites' own word, so it checks our reading, not the operator. And the replay used each day's finished files, except
for 25 Dec, so it does not show what a file lacked at the hour it was read.

Why GLONASS differed most: its health word has three bits and only the top one means "do not use" (GLONASS interface
document, section 4.4). Receivers write the word three ways. The daily file keeps one receiver's record, and any
value but 0 was read as not usable:

```
R02 2026 12 24 21 15 00   one receiver, health 0      another receiver, same message, health 1
```

## What is left

1. **Broadcast flag**: built. No new table, no change to the server.
2. **The same rule for Galileo and GPS notices**: today an unreadable page stops the whole run. The last reading should
   stand until its limit instead.
3. **QZSS notices as the operator's word**, as for GPS and Galileo.
4. **Signal ID changes from the notices** and from the broadcast orbit, proposed to a person, not two weeks later.
5. **The time of the reading on the satellite's card**, which needs a small change to the server's snapshot.

Left out on purpose:
- A vote between sources, or a confidence figure. Four files with one satellite's message are one witness, not four.
- DLR's file as a fourth input: at every run the hourly file already had newer messages.
- News as a decider: it says what someone reported, not what the satellite does now.
- A new table, queue or service: assertions, decisions and rule order already hold all of this.
- galmon.eu, which is on hold until its maintainer has been told.
