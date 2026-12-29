# Satellite registry

Which satellite is which. `satellites.csv` and `signal_ids.csv` are built from the
International GNSS Service (IGS) satellite metadata file by `scripts/build_registry.py`.
**Do not edit those two by hand**: a change arrives as a pull request that a person reviews.

    python scripts/build_registry.py
    git diff registry/        # the change report; empty means nothing changed at the source

| File | Kept by | What it holds |
|---|---|---|
| `satellites.csv` | the build script | One row per physical satellite |
| `signal_ids.csv` | the build script | One row per satellite per signal-ID period |
| `sightings.csv` | the build script | Satellites CelesTrak lists before the IGS file does |
| `unidentified.csv` | the build script | Payloads Space-Track lists in a navigation orbit that no other table has yet |
| `constellations.csv` | a person | Which system each SVN letter stands for |
| `catalogue.csv` | its own build script | Owner and status of each satellite, as a second source states them |
| `dashboard_satellites.csv` | a person | Which satellites the dashboard tracks, and its name for each |
| `dashboard_systems.csv` | a person | Which dashboard page each system is, its registry name, block prefixes, orbit kind and order |
| `left_out.csv` | a person | Satellites with a signal ID today that the dashboard leaves out on purpose, each with why and a source; every other one must be tracked (`tests/test_registry_coverage.py`) |
| `launch_corrections.csv` | a person | Launch dates the IGS file has wrong: the date it gives, the right one and a source. The build script writes the right one into the `note` and says what the file had; a row stops applying once the IGS file changes that date |
| `clock_record.csv` | a person | Satellites that lost atomic clocks in orbit, with what failed, when and a named source; shown beside the clock score |
| `stops.csv` | a person | Satellites that stopped: in service, left it and not back, planned or not. `stopped_on` is the first day out of service, with a named source: the first day of the outage it never came back from, by its operator's notices (GPS, Galileo); the day its slot's signal ID ended (GLONASS, BeiDou); the day it was reported, where no day is published (`what` says so). Signal IDs come from the IGS file, not GCAT, which marks hardly any stop after February 2023; for GPS that file can be months late, so read the decommissioning NANU. GLONASS satellites moved to an ID above R24 were not in service on 26 Dec 2026. An outage "until further notice" is not a stop. An empty `stopped_on` is a satellite that was never part of the main constellation, so it is left out of the count. Only designs with a figure in `design_life.csv` belong here. Every score uses it (`analysis/stop_chance.py`); if a satellite comes back, delete its row |
| `declared_use.csv` | a person | What a named source says a satellite is used for, in its own words (`what`), and whether that means it is in use (`in_use`, yes or no). The Almanac holds it as a decided fact and pages read it there (`almanac/facts.py`). `no` makes its operating status "not usable", unless a message heard from the satellite itself in the last three days says otherwise. When our operating status does not know, one in use with no navigation message is silent, any other is no data |
| `planned_launches.csv` | a person | Planned launches of navigation satellites. One row is one statement by one source about one launch (`launch_key`), so a row holds only what that source says: what it does not say stays empty. Rows are added, never edited: a new date is a new row, and the newest one shows. `date_words` is the date as said; `date_from` and `date_to` are the first and last day those words allow, empty when no calendar date is said. A date a satellite is ready, delivered or in service is not a launch date and goes in `note`. `state` is `planned`, `launched` or `cancelled`. No row means we found no plan, never that there is none. No risk rule reads it |
| `rockets.csv` | `scripts/count_rocket_launches.py` | How each of those rockets has done, one letter a launch, counted from GCAT's launch list on `counted_on` |
| `design_life.csv` | a person | Per block: `block`, `years`, `source`, `url`, `other_years`, `other_source`; the shorter reviewed figure is in `years`, both sources are retained. Empty years mean no data. A per-satellite `bus_budgets.csv` design-life override wins for risk; the Library NVS figure uses IRS-2G. |
| `bus_budgets.csv` | a person | Per satellite, when an operator has published it: design life (years), station-keeping budget (m/s), source name and link, and how sure; empty rows fall back to the typical figure in `analysis/forecast_settings.py` (the fuel forecast says which) |
| `signals_declared.csv` | a person | Per satellite design (block): each signal and service its operator declares, its band, whether it is open or authorized, and the document it is declared in, with a link; each Overview tile sets the signals heard against it (`ui/signals_view.py`) |

Code reads and writes these tables through `evidence/registry_tables.py`; file names
and column names are written down once, in `evidence/registry_settings.py`.

## satellites.csv: one row per physical satellite

| Column | Meaning |
|---|---|
| `svn` | Space vehicle number, one per physical satellite. The key for everything else. |
| `constellation` | GPS, GLONASS, Galileo, BeiDou, QZSS or NavIC. |
| `block` | The satellite's design generation, as the IGS file names it. |
| `cospar_id` | International launch designator. |
| `catalogue_no` | Catalogue number (NORAD ID), the key used by orbit data. |
| `signal_id_now` | The signal ID (PRN) the IGS file assigns to it today. Blank if none. An assignment is not proof that it is broadcasting. |
| `plane`, `slot` | Where it sits today, as the IGS file states it. Blank if not given. |
| `note` | The IGS file's comment, usually launch date and name. |

## signal_ids.csv: one row per satellite per signal-ID period

| Column | Meaning |
|---|---|
| `svn` | The satellite. |
| `signal_id` | The signal ID (PRN) assigned to it in this period. |
| `valid_from`, `valid_to` | Start and end in UTC. A blank end means it still holds. |
| `note` | The IGS file's comment, often the operator's notice number. |

A signal ID can pass from one satellite to another, so join signal data on the
signal ID **and** the time, never on the signal ID alone.

## sightings.csv: satellites CelesTrak lists before the IGS file does

The IGS file can take weeks to list a new satellite. Each week the build script also reads
CelesTrak's GNSS group, and a satellite named as in `SIGHTING_NAMES` (`evidence/registry_settings.py`;
every system) whose catalogue number the IGS file lacks is proposed here, in the
columns of `satellites.csv`, under a stand-in SVN: the system letter, a dash and the catalogue
number (`I-101228`). Approving it also adds it to `dashboard_satellites.csv`. Once the IGS file
lists that catalogue number, the row leaves this table and the dashboard row moves to the
IGS file's SVN, in the same kind of proposal.

## unidentified.csv: payloads Space-Track lists before anyone has named them

Space-Track holds the US Space Force's catalogue, so a new payload is there as soon as it is tracked. The archive
keeps a daily copy of its list of payloads launched in the last 60 days (group `launches`). Each week the build script
keeps the ones whose orbit has a navigation satellite's shape (`NAVIGATION_ORBITS` in `evidence/settings.py`) and that
neither `satellites.csv` nor `sightings.csv` lists. Nothing here is tracked on the dashboard: Space-Track says an
object exists, not that it is a navigation satellite or whose. A person reads the proposal, matches it to a launch
in the news, and either waits for the IGS file or adds a sighting. Geostationary navigation satellites (orbit tilt
near 0) look like every communications satellite and are not found this way.

## constellations.csv: one row per navigation system

| Column | Meaning |
|---|---|
| `svn_letter` | The first letter of every SVN in that system. |
| `constellation` | The system's name as shown to readers. |

If the IGS file ever lists a system whose letter is not here, the build stops and
says so. A person adds the row after looking.

## catalogue.csv: one row per satellite, from a second source

Built by `scripts/build_catalogue_table.py` from the General Catalog of Artificial Space
Objects (GCAT) by Jonathan McDowell, matched to `satellites.csv` by catalogue number.
**Do not edit by hand.** Values are kept exactly as the catalogue writes them. The
catalogue is released under CC-BY: wherever its data is shown, cite it as
"data from GCAT (J. McDowell, planet4589.org/space/gcat)".

| Column | Meaning |
|---|---|
| `svn` | The satellite. |
| `cospar_id` | International launch designator, as the catalogue gives it. Compare with the one in `satellites.csv`. |
| `name` | The catalogue's name for the payload. |
| `owner`, `state` | The catalogue's codes for the owner or operator, and for its country or organisation. |
| `status` | The catalogue's status code. `O` is in orbit. `N` means its name or owner changed on some date and the later record is kept elsewhere in the catalogue. |
| `orbit_class` | The kind of orbit early in its working life, not necessarily today's. |
| `last_known_active` | When the catalogue's author last knew it to be active. He says he updates this patchily. |
| `operations_ended` | When regular operations ended. `*` means it is believed to be still operating. |
| `mission_result` | `S` success, `F` failed early, `U` unknown. |

A row of blanks means the catalogue does not list that satellite yet. The two sources are
kept by different people, so they are never guaranteed to be in step.

    python scripts/build_catalogue_table.py --archive FOLDER --report DISAGREEMENTS.md

The report lists where this table and `satellites.csv` disagree, and picks no winner.

## dashboard_satellites.csv: one row per satellite the dashboard tracks

| Column | Meaning |
|---|---|
| `svn` | The satellite. Its catalogue number and constellation are looked up in `satellites.csv`. |
| `dashboard_name` | The name the dashboard shows. Orbit data, service requirements and recorded scores are all keyed by it, so changing one is a change to the dashboard, not a correction. |
| `added` | When this satellite was added to the tracked list (`YYYY-MM-DD`, UTC). Left blank for rows that predate this record. |

Row order is the order the dashboard shows them in. `config/config.py` builds its three
satellite lists from this table. Adding a satellite here is the team's decision.

**Adding or removing a row can move other satellites' scores**, even when the new satellite
has no orbit data: the dashboard takes the size of a constellation to be the number of
rows here. The recorded-score tests fail on any proposal that moves a score, so a proposal
to add or remove a satellite must say which scores move, and re-record them on approval.

This table and `satellites.csv` are each approved by a person, at different times. If a
row names an SVN that `satellites.csv` does not have, the dashboard runs without that
satellite and shows a notice naming it. A test fails on any proposal that would cause it.

## dashboard_systems.csv: one row per dashboard page

| Column | Meaning |
|---|---|
| `page_name` | The system as the dashboard names it: NavIC, QZSS, BeiDou-3, BeiDou-3 MEO, GPS, GLONASS or Galileo. |
| `registry_name` | The same system in `satellites.csv` and `constellations.csv`. BeiDou-3 and BeiDou-3 MEO are both `BeiDou`. |
| `block_prefixes` | The registry `block` starts that pick out a part page's satellites. Blank means the page takes the whole constellation, except the blocks a part page takes. |
| `orbit_kind` | `regional` for the GEO and IGSO pages, `global` for the MEO pages. |
| `order` | The order the dashboard shows the systems in. |
| `generation_prefix` | The registry `block` start for the 3D view's "All" generation; blank takes every block. |

## What these tables do not say

Whether a satellite is providing a navigation service. The IGS file does not carry that,
and the catalogue's "still operating" is not the same thing: a satellite can be operated
without providing one.
