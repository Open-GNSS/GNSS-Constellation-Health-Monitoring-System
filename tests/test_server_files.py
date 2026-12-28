"""Guards for server-side updater files and privilege boundaries."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import open_pages


ROOT = Path(__file__).resolve().parent.parent


def test_server_shell_scripts_parse_with_bash_n():
    """The server scripts stay valid shell syntax."""
    for script in ("server/update.sh", "server/setup.sh", "server/history-pull.sh", "server/copies.sh"):   # bash -n checks only its first file
        subprocess.run(["bash", "-n", str(ROOT / script)], check=True)


def test_update_script_stays_out_of_root_write_paths_and_uses_only_allowed_commands():
    """The updater never writes system files; as root it only starts and stops the two copies and restarts the console."""
    text = (ROOT / "server/update.sh").read_text()

    for forbidden in ("/etc/", "daemon-reload", "install -m", "cloudflared"):
        assert forbidden not in text

    assert set(re.findall(r"sudo .*?systemctl \S+ \S+", text)) == {
        'sudo -n /usr/bin/systemctl start "opengnss-dashboard@$copy"',
        'sudo -n /usr/bin/systemctl start "opengnss-dashboard@$live"',
        'sudo -n /usr/bin/systemctl start "opengnss-dashboard@$spare"',
        'sudo -n /usr/bin/systemctl start "opengnss-dashboard@$back_on"',
        'sudo -n /usr/bin/systemctl stop "opengnss-dashboard@$live"',
        'sudo -n /usr/bin/systemctl stop "opengnss-dashboard@$1"',
        'sudo -n /usr/bin/systemctl reload "opengnss-dashboard@$1"',
        'sudo -n /usr/bin/systemctl reload "opengnss-dashboard@$copy"',
        "sudo -n /usr/bin/systemctl restart opengnss-console",
    }


def test_update_script_opens_every_page_of_the_new_copy_before_visitors_get_it():
    """Visitors' link moves only after the new copy has started and opened its pages; the old copy is not touched."""
    text = (ROOT / "server/update.sh").read_text()
    switch = '\n    send_visitors "$spare"\nfi\n'

    # The checker is that of the version visitors are on; the new one's own only says whether a score was lost
    assert text.index('check_pages "$live_release" "$copy" || return') < text.index('check_pages "$release_dir" "$copy" --home-only --beside')
    assert text.count('"$LIVE_LINK"\n') == 1 and 'swap_link "$(socket_of "$1")" "$LIVE_LINK"' in text   # one place moves it
    assert text.index('\n    start_copy "$spare" "$release_dir" || result=$?') < text.index("fail_update \"${refused:-a page of") < text.index(switch)
    assert 'stop_copy "$live"' not in text


def test_update_script_uses_immutable_release_and_venv_layout():
    """Updates happen in /opt/opengnss/releases with hashed immutable venvs and an atomic current flip."""
    text = (ROOT / "server/update.sh").read_text()

    for required in (
        'REPO_DIR="$APP_ROOT/repo"',
        'RELEASES_DIR="$APP_ROOT/releases"',
        'VENV_ROOT="$APP_ROOT/venvs"',
        'CURRENT_LINK="$APP_ROOT/current"',
        'req_hash=$(sha256sum "$release_dir/requirements.txt"',
        'ln -sfn "$venv_dir" "$release_dir/.venv"',
        'ln -sfn "$1" "$2.next.$$"',
        'mv -Tf "$2.next.$$" "$2"',
        'swap_link "$release_dir" "$CURRENT_LINK"',
    ):
        assert required in text

    assert "git reset -q --hard" not in text
    assert ".venv/bin/pip install -q -r requirements.txt" not in text


def test_update_script_keeps_newest_releases_without_deleting_live_or_previous():
    """Release pruning keeps newest releases and never deletes live/previous/restarted targets."""
    text = (ROOT / "server/update.sh").read_text()

    assert "KEEP_RELEASES=3" in text
    assert "cleanup_releases()" in text
    assert 'keep["$live_dir"]=1' in text
    assert 'keep["$previous_dir"]=1' in text
    assert 'readlink -f "$APP_ROOT/copy-a" "$APP_ROOT/copy-b"; cat "$CONSOLE_RELEASE_FILE"' in text   # what runs
    assert 'tail -n 1 "$state_file"' in text   # each record keeps the release before it
    assert 'keep["$running_release"]=1' in text
    assert 'cleanup_releases "$release_dir" "$old_release"' in text


def test_update_script_counts_failures_and_skips_only_after_three_attempts():
    """A failure that may pass (a refused download) does not skip a commit until the third run."""
    text = (ROOT / "server/update.sh").read_text()

    assert "FAIL_LIMIT=3" in text
    assert '[ "$failures" -ge "$FAIL_LIMIT" ] && echo "$new_commit" > "$SKIP_FILE"' in text


def test_a_new_copy_may_take_its_time_and_leaves_visitors_the_processor():
    """25 Dec: on the server Home of a new copy took over 120 s, the limit then, and the move to two copies was given up."""
    unit = (ROOT / "server/opengnss-dashboard@.service").read_text()
    started, reloaded = (re.search(rf"^{line}=\+/bin/sh -c '(.*)'$", unit, re.M)[1] for line in ("ExecStartPost", "ExecReload"))
    visitors = 'if [ "$$(readlink /opt/opengnss/live.sock)" = %t/opengnss-dashboard-%i/app.sock ]; then '

    assert started.startswith(visitors + "systemctl set-property --runtime %n CPUQuota=; else ")   # never on visitors' copy
    assert started.endswith("CPUQuota=10%%; fi || true")   # a limit that cannot be set never stops a copy from starting
    assert reloaded.endswith("; exec systemctl set-property --runtime %n CPUQuota=")   # any reload takes it away, or fails
    update, move = ((ROOT / "server" / script).read_text() for script in ("update.sh", "copies.sh"))   # and before the switch
    lifted = update.index('systemctl reload "opengnss-dashboard@$copy" || return "$NOT_READY"')
    assert update.index("check_pages", update.index("start_copy() {")) < lifted < update.index("\nstop_copy() {")
    assert re.search(r'--beside "\$ONE_URL" \\\n +&& systemctl reload opengnss-dashboard@a \\\n +&& as_deploy ln', move)
    # open_pages.py knows how long; only the undo, which cannot wait, and a look at a copy that has been warm for minutes are shorter
    shorter = {"update.sh": ['--page-timeout "$WARM_TIMEOUT"'] + ['--page-timeout "$LOOK_TIMEOUT"'] * 2, "copies.sh": ["--page-timeout 30"]}
    for script, limits in shorter.items():
        assert re.findall(r"--page-timeout \S+", (ROOT / "server" / script).read_text()) == limits
    assert "default=1800" in (ROOT / "scripts/open_pages.py").read_text()
    timer = (ROOT / "server/opengnss-update.timer").read_text()
    assert "OnUnitInactiveSec=5min" in timer and "OnUnitActiveSec" not in timer


def test_what_a_run_cut_short_leaves_is_finished_by_the_next():
    """The watch and the hold are written in one step; the hold goes only once a later release is live."""
    text = (ROOT / "server/update.sh").read_text()

    # On the disk before it gets its name: after a power cut an empty hold would hold nothing
    whole = text[text.index("\nwrite_whole() {"):text.index("\nwrite_watch() {")]
    assert whole.index('printf') < whole.index('sync "$1.next"') < whole.index('mv -f "$1.next" "$1"') < whole.index('sync "${1%/*}"')
    for state in ("WATCH", "HOLD", "CONSOLE_PENDING", "WATCHED"):   # the name too is on the disk before visitors are moved
        name = state if state == "CONSOLE_PENDING" else f"{state}_FILE"
        assert f'write_whole "${name}"' in text and f'>"${name}"' not in text
    back = text[text.index("\ngo_back() {"):text.index("\nstart_console() {")]
    assert back.index("HOLD_FILE") < back.index("send_visitors") < back.index("start_console") < back.index("end_watch") < back.index("fail_update")
    assert text.index('\n    send_visitors "$spare"\nfi\n') < text.index('\nrm -f "$HOLD_FILE"   # only now')
    assert text.index('\n    send_visitors "$spare"\nfi\n') < text.index('rm -f "$SCORES_FILE"')   # else what let it through is forgotten
    assert text.index('write_whole "$CONSOLE_PENDING"') < text.index('\nswap_link "$release_dir" "$CURRENT_LINK"')


FINE = "OK: home 1.0 s\nOK: library 1.0 s\nOK: news 1.0 s\n"
BAD_LIBRARY = FINE.replace("OK: library 1.0 s", "ERROR: library 0.2 s\n  - RuntimeError: broken")


@pytest.mark.parametrize("looks, before, holds, restarts, says", [
    ((BAD_LIBRARY, BAD_LIBRARY), FINE, 200, (0, 0), "BACK: library: RuntimeError: broken."),
    ((BAD_LIBRARY, FINE), FINE, 200, (0, 0), "STAYS"),
    ((BAD_LIBRARY, BAD_LIBRARY), BAD_LIBRARY, 200, (0, 0), "ALERT: new may have failed"),
    # another page of the version before fails: that is no reason to stay on the bad one
    ((BAD_LIBRARY, BAD_LIBRARY), FINE.replace("OK: news 1.0 s", "ERROR: news 0.1 s"), 200, (0, 0), "BACK: library"),
    ((BAD_LIBRARY, BAD_LIBRARY), "ERROR: home 0.1 s\n", 200, (0, 0), "ALERT: new may have failed"),   # it does not open
    ((BAD_LIBRARY, BAD_LIBRARY), "", 200, (0, 0), "ALERT: new may have failed"),
    ((FINE, FINE), FINE, 350, (0, 0), "BACK: it holds 350 MB of memory, the version before 200 MB."),
    # memory at the first look and again while the version before is looked at, but not at the second look
    ((FINE.replace("news 1.0", "news 30.0"),) * 2, FINE.replace("news 1.0", "news 20.0"), (350, 250, 350), (0, 0), "STAYS"),
    ((FINE, FINE), FINE, 200, (2, 0), "BACK: it restarted by itself 2 times."),
    ((FINE, FINE), FINE, 200, (2, 2), "ALERT: new may have failed, but the version before it fails too"),
    ((FINE.replace("news 1.0", "news 30.0"),) * 2, FINE.replace("news 1.0", "news 20.0"), 200, (0, 0), "STAYS"),   # a slow source
    # 11 s is no failure beside 10 s in the version before: only the second look saw one
    ((FINE.replace("library 1.0", "library 11.0"), BAD_LIBRARY), FINE.replace("library 1.0", "library 10.0"), 200, (0, 0), "STAYS"),
    ((FINE, FINE), FINE, (350, 350, 600), (0, 0, 350), "STAYS"),   # as much as the version before, at both looks
    ((BAD_LIBRARY, BAD_LIBRARY), FINE, 200, (2, 2), "BACK: library: "),   # both restart; the one before at least shows this page
    # 11 s and then 13 s, beside 6 s: only the second is more than twice as long
    ((FINE.replace("news 1.0", "news 11.0"), FINE.replace("news 1.0", "news 13.0")), FINE.replace("news 1.0", "news 6.0"), 200, (0, 0), "STAYS"),
    ((FINE.replace("news 1.0", "news 12.5"), FINE.replace("news 1.0", "news 13.0")), FINE.replace("news 1.0", "news 6.0"), 200, (0, 0), "BACK: news took"),
    # as slow in the version before, where another page fails: no reason for an alert
    ((FINE.replace("news 1.0", "news 30.0"),) * 2, BAD_LIBRARY.replace("news 1.0", "news 20.0"), 200, (0, 0), "STAYS"),
    # it stopped before News, after an error elsewhere: nobody knows how slow News is there
    ((FINE.replace("news 1.0", "news 30.0"),) * 2, BAD_LIBRARY.replace("OK: news 1.0 s", "TOO SLOW: orbits was not drawn within 120 s"), 200, (0, 0),
     "ALERT: new may have failed"),
    ((BAD_LIBRARY, BAD_LIBRARY), "OK: home 1.0 s\nKILLED\n", 200, (0, 0), "ALERT: new may have failed, but the version before it"),
])
def test_visitors_go_back_only_for_what_lasts_and_the_version_before_does_better(tmp_path, looks, before, holds, restarts, says):
    """The updater's own watch(), with stand-ins for the copies: a is the new one, b the one before it, which held 200 MB."""
    text = (ROOT / "server/update.sh").read_text()
    own = text[text.index("\nsigns() {"):text.index("\nwarm() {")] + text[text.index("\nlook() {"):text.index("\nwrite_whole() {")]
    own += text[text.index("\nwatch() {"):text.index("\ngo_back() {")]
    holds = holds if isinstance(holds, tuple) else (holds,) * 3
    for name, words in {"a1": looks[0], "a2": looks[1], "b": before}.items():
        (tmp_path / name).write_text(words)
    (tmp_path / "holds").write_text("".join(f"{mb}\n" for mb in holds))
    stand_ins = f"""
set -euo pipefail
cd "$1"; SEEN=$1 APP_ROOT=$1 COMPARE="$1/compare" live=a spare=b LOOKS=3 looks=2 REPORT_ONLY=10 AGAIN_SECONDS=0 LOOK_TIMEOUT=1 before_mb=200
watched=/r/new before=/r/old
printf '#!/bin/sh\\nexec {sys.executable} {ROOT}/server/compare_copies.py "$@"\\n' >compare; chmod +x compare
warm() {{ :; }}; settle() {{ :; }}; swap_link() {{ :; }}; stop_copy() {{ :; }}; sudo() {{ :; }}; hc_ping() {{ :; }}
write_watch() {{ :; }}; end_watch() {{ :; }}; watched_before() {{ echo 10; }}
systemctl() {{ case "$*" in *@a) echo {restarts[0]} ;; *) echo {restarts[1]} ;; esac; }}
memory_mb() {{ if [ "$1" = b ]; then echo {restarts[2] if len(restarts) > 2 else 200}; else head -n 1 holds; sed 1d holds >left; mv left holds; fi; }}
check_pages() {{
    local said=b; if [ "$2" = a ]; then said=a1; [ ! -e looked ] || said=a2; touch looked; fi
    cat "$said"; ! grep -q KILLED "$said" || return 137
    [ -s "$said" ] && ! grep -q '^ERROR' "$said"
}}
go_back() {{ echo "BACK: $says"; exit 0; }}
fail_update() {{ echo "ALERT: $1"; exit 1; }}
"""
    run = subprocess.run(["bash", "-c", stand_ins + own + "\nwatch\necho STAYS\n", "bash", tmp_path], capture_output=True, text=True)
    ends = [line for line in run.stdout.splitlines() if line.startswith(("BACK", "ALERT", "STAYS"))]
    assert len(ends) == 1 and ends[0].startswith(says), run.stdout + run.stderr


def test_a_home_that_fails_at_the_second_try_is_not_blamed_on_the_scores(tmp_path):
    """The first try saw other scores, the second an error: the alert must give the error, so no reason is left behind."""
    text = (ROOT / "server/update.sh").read_text()
    own = text[text.index("\nsame_scores() {"):text.index("\nstop_copy() {")]
    start = """set -euo pipefail
SEEN=$1 SCORES_FILE=$1/none live=a live_release=/r/old COMPARE=differ AGAIN_SECONDS=0 refused=""
differ() { echo "GPS from 94 to 80"; return 1; }; score_rule() { echo rule; }
check_pages() { [ "$2" = a ] || [ ! -e "$SEEN/tried" ] || return 1; [ "$2" = a ] || touch "$SEEN/tried"; }
"""
    run = subprocess.run(["bash", "-c", start + own + '\nsame_scores b /r/new || echo "ended with $?, reason: $refused."\n', "bash", tmp_path],
                         capture_output=True, text=True)
    assert run.stdout == "ended with 1, reason: .\n", run.stdout + run.stderr


def test_a_console_release_that_cannot_be_written_down_alerts(tmp_path):
    """Called from an "if", where bash ignores a command that fails: it would restart the console and say all is well."""
    text = (ROOT / "server/update.sh").read_text()
    own = text[text.index("\nrecord_service_release() {"):text.index("\ncleanup_releases() {")]
    own += text[text.index("\nstart_console() {"):text.index("\nconsole_or_back() {")]
    start = f"""set -euo pipefail
CONSOLE_RELEASE_FILE={tmp_path}/none/console-release
systemctl() {{ :; }}; restart_console() {{ echo RESTARTS; }}; fail_update() {{ echo "ALERT: $1"; exit 1; }}
"""
    run = subprocess.run(["bash", "-c", start + own + "\nif start_console /r/new; then echo well; fi\n"], capture_output=True, text=True)
    assert run.returncode == 1 and run.stdout.startswith("ALERT: ") and "RESTARTS" not in run.stdout


def test_an_unexpected_end_inside_a_function_alerts_once(tmp_path):
    """Bash keeps an ERR trap out of functions, so the alert hangs on the end of the script."""
    text = (ROOT / "server/update.sh").read_text()
    alarm = text[text.index("\nfail_update() {"):text.index("\nkeep_waiting() {")]
    start = 'set -euo pipefail\nHC_SENT=0; LOG_FILE=$1/log; SEEN=$1/seen; echo said >"$LOG_FILE"\nhc_ping() { echo "ping: $1 $2"; }\npass_on_last_words() { :; }\n'

    def ends(last):
        run = subprocess.run(["bash", "-c", start + alarm + last, "bash", tmp_path], capture_output=True, text=True)
        return run.returncode, run.stdout.count("ping: fail")

    assert ends("\nlook() { false; echo on; }\nlook\n") == (1, 1)
    assert ends("\nfail_update known\n") == (1, 1)
    assert ends("\nexit 0\n") == (0, 0)
    assert not (tmp_path / "log").exists()


def test_no_room_or_not_ready_never_counts_against_a_version():
    """Too little memory, or a score the new copy could not work out: visitors stay and the next run tries again."""
    text = (ROOT / "server/update.sh").read_text()

    refused = text[text.index('if [ "$has_mb" -lt "$COPY_NEEDS_MB" ]'):text.index('\n    start_copy "$spare" "$release_dir" ||')]
    assert "exit 0" in refused and "SKIP_FILE" not in refused and '"$new_commit.no-room"' in refused   # its own count
    assert '[ "$refusals" -eq "$FAIL_LIMIT" ]; then make_room' in refused   # one restart for a version, not one each time
    assert text.index("is not ready; visitors stay") < text.index('failures=$(record_failure "$new_commit")')
    assert re.search(r"^NOT_READY=(\d+)", text, re.M)[1] == str(open_pages.NOT_READY)


def test_a_copy_no_visitor_is_on_goes_first_when_memory_runs_out():
    unit = (ROOT / "server/opengnss-dashboard@.service").read_text()

    assert "OOMScoreAdjust=-500" in unit and "Type=exec" in unit   # exec: the process is its own user's before its score is written
    started, reloaded = (re.search(rf"^{line}=\+/bin/sh -c '(.*)'$", unit, re.M)[1] for line in ("ExecStartPost", "ExecReload"))
    assert "else echo 0 >/proc/${MAINPID}/oom_score_adj" in started and "|| score=-500; echo $$score >" in reloaded
    text = (ROOT / "server/update.sh").read_text()
    assert 'swap_link "$(socket_of "$1")" "$LIVE_LINK"\n    settle a\n    settle b\n' in text
    assert text.index('\nsettle "$live"') < text.index("git fetch")   # a missed one is put right by the next run
    text = (ROOT / "server/copies.sh").read_text()   # the move to two copies and back: the one visitors are on goes last
    assert text.index("goes_last opengnss-dashboard ") < text.index("systemctl start opengnss-dashboard@a")
    assert text.index('goes_last "opengnss-dashboard@$copy"') < text.index("systemctl enable -q --now opengnss-dashboard\n")


def test_update_script_records_the_consoles_release_before_its_restart():
    """The console's release is written down, in one step, before the restart, so cleanup never removes what it runs."""
    text = (ROOT / "server/update.sh").read_text()

    assert 'tmp_file="$state_dir/.${state_file##*/}.tmp.$$"' in text
    assert 'mv -f "$tmp_file" "$state_file"' in text
    assert re.search(r'record_service_release "\$CONSOLE_RELEASE_FILE" "\$1" \|\| fail_update .*\n    restart_console\n', text)
    assert text.count("systemctl restart opengnss-console") == 1 and len(re.findall(r"^ +restart_console$", text, re.M)) == 1


def test_update_script_prunes_venvs_not_referenced_by_kept_releases():
    """Venv cleanup follows the kept release set so current/previous/recorded environments survive."""
    text = (ROOT / "server/update.sh").read_text()

    assert "local -A keep_venvs=()" in text
    assert 'release_venv=$(readlink -f "$path/.venv" 2>/dev/null || true)' in text
    assert 'keep_venvs["$release_venv"]=1' in text
    assert 'done < <(find "$VENV_ROOT" -mindepth 1 -maxdepth 1 -type d -print)' in text
    assert '[ -n "${keep_venvs[$path]:-}" ] && continue' in text
    assert 'rm -rf "$path"' in text


def test_update_script_stops_the_failed_copy_and_cleans_up_before_it_reports():
    """A failed copy is stopped and its release cleaned up before the updater ends."""
    text = (ROOT / "server/update.sh").read_text()
    failed = text.split('start_copy "$spare" "$release_dir" || result=$?', 1)[1]

    assert failed.index('stop_copy "$spare"') < failed.index("cleanup_releases") < failed.index("fail_update \"${refused:-a page of")


def test_the_updaters_last_words_are_passed_on_before_it_ends(tmp_path):
    """systemd ends what is left of the service with it, so the line that says why must have left tee by then."""
    text = (ROOT / "server/update.sh").read_text()
    start = text[text.index("LOG_FILE=$(mktemp"):text.index("keep_waiting() {")].replace("/tmp/", f"{tmp_path}/")
    (tmp_path / "tee").write_text(f"#!/bin/sh\nsleep 0.3\ncat >> {tmp_path}/journal\n")   # a slow one
    (tmp_path / "tee").chmod(0o755)
    subprocess.run([tmp_path / "tee"], stdin=subprocess.DEVNULL)   # a Mac checks a new program at its first run, for seconds when busy

    ended = subprocess.run(["bash", "-c", f"set -Eeuo pipefail\nPATH={tmp_path}:$PATH\nHC_BASE_URL=\n{start}\nfail_update 'the last words'"])

    assert ended.returncode == 1
    assert (tmp_path / "journal").exists() and "the last words" in (tmp_path / "journal").read_text()


def test_update_service_runs_as_deploy_user_with_state_directory():
    """The update service runs as opengnss-deploy and gets a systemd state directory."""
    text = (ROOT / "server/opengnss-update.service").read_text()

    assert "User=opengnss-deploy" in text
    assert "StateDirectory=opengnss-update" in text
    assert "LoadCredential=healthchecks-key:/etc/opengnss/healthchecks-key" in text
    assert "MemoryMax=550M" in text
    assert "Nice=10" in text


def test_home_is_opened_on_the_hour_as_the_deploy_user():
    """Scores are kept per UTC hour (ui/home_data.py keys): the timer must fire on the hour, not within a minute of it."""
    timer, service = ((ROOT / f"server/opengnss-ready.{kind}").read_text() for kind in ("timer", "service"))

    assert "OnCalendar=*:0/5" in timer and "AccuracySec=1s" in timer
    assert "User=opengnss-deploy" in service and "ConditionPathExists=/opt/opengnss/live.sock" in service
    assert "scripts/open_pages.py /opt/opengnss/live.sock --home-only" in service
    assert "opengnss-ready.timer" in (ROOT / "server/setup.sh").read_text()
    # It never takes the memory the updater measures: it skips its turn, or the updater waits for its end
    assert "ExecCondition=" in service and "ActiveState opengnss-update.service" in service and "TimeoutStartSec=" in service
    assert re.search(r"^After=.*opengnss-ready\.service", (ROOT / "server/opengnss-update.service").read_text(), re.M)


def test_history_service_runs_as_deploy_user_with_state_directory_and_credential():
    """The history pull service runs as opengnss-deploy with its own state directory and key credential."""
    text = (ROOT / "server/opengnss-history.service").read_text()

    assert "User=opengnss-deploy" in text
    assert "StateDirectory=opengnss-history" in text
    assert "LoadCredential=archive-key:/etc/opengnss/archive-read-key" in text
    assert "LoadCredential=healthchecks-key:/etc/opengnss/healthchecks-key" in text
    assert "MemoryMax=200M" in text
    assert "Nice=10" in text


def test_units_run_from_their_release_links_and_read_the_published_history():
    """Each copy runs from its own link; the console and the single dashboard (the undo) from /opt/opengnss/current."""
    copy = (ROOT / "server/opengnss-dashboard@.service").read_text()
    single = (ROOT / "server/opengnss-dashboard.service").read_text()
    console = (ROOT / "server/opengnss-console.service").read_text()

    assert "WorkingDirectory=/opt/opengnss/copy-%i" in copy
    assert "ConditionPathExists=/opt/opengnss/copy-%i" in copy
    assert "ExecStart=/opt/opengnss/copy-%i/.venv/bin/streamlit run dashboard.py --server.address unix://" in copy
    assert "WorkingDirectory=/opt/opengnss/current" in single
    assert "ExecStart=/opt/opengnss/current/.venv/bin/streamlit run dashboard.py" in single
    for dashboard in (copy, single):
        assert "ORBIT_HISTORY_DIR=/var/lib/opengnss-history/current/orbits/space-track-history" in dashboard
        assert "OOMScoreAdjust=-500" in dashboard   # the console goes first
    assert "WorkingDirectory=/opt/opengnss/current" in console
    assert "ExecStart=/opt/opengnss/current/.venv/bin/streamlit run admin.py" in console
    assert "OOMScoreAdjust=500" in console


def test_the_tunnel_reaches_the_link_the_updater_moves():
    """One name for visitors' socket everywhere, reached through a normal address: over HTTP/2, cloudflared 2026.11.2
    refuses every WebSocket to a unix: service (25 Dec), and a page without its WebSocket stays empty."""
    tunnel = (ROOT / "server/cloudflared.yml").read_text()
    assert "service: unix" not in tunnel and "service: http://127.0.0.1:8500\n" in tunnel
    assert "    originRequest:\n      keepAliveConnections: -1 " in tunnel   # a kept one leads to the copy that was live before
    assert "ListenStream=127.0.0.1:8500\n" in (ROOT / "server/opengnss-live.socket").read_text()
    assert "LIVE_URL=http://127.0.0.1:8500 " in (ROOT / "server/copies.sh").read_text()
    passes_on = (ROOT / "server/opengnss-live.service").read_text()
    assert "systemd-socket-proxyd" in passes_on and " /opt/opengnss/live.sock\n" in passes_on
    assert "OOMScoreAdjust=-900" in passes_on   # every visitor goes through it
    assert '"$SOURCE_DIR"/*.socket' in (ROOT / "server/setup.sh").read_text()
    for name in ("update.sh", "copies.sh"):
        text = (ROOT / "server" / name).read_text()
        assert "APP_ROOT=/opt/opengnss\n" in text and 'LIVE_LINK="$APP_ROOT/live.sock"' in text
        assert "/run/opengnss-dashboard-" in text and "/app.sock" in text
    unit = (ROOT / "server/opengnss-dashboard@.service").read_text()
    assert "RuntimeDirectory=opengnss-dashboard-%i\n" in unit and "unix://%t/opengnss-dashboard-%i/app.sock" in unit


def test_history_pull_script_validates_staged_snapshot_before_atomic_publish():
    """History updates validate staged JSON before moving the current symlink."""
    text = (ROOT / "server/history-pull.sh").read_text()

    for required in (
        'STAGING_DIR="$STATE_DIR/staging"',
        'CURRENT_LINK="$STATE_DIR/current"',
        'cp -a "$ARCHIVE_DIR/$SPARSE_PATH" "$stage_dir/orbits/space-track-history"',
        'candidate_files = sorted(candidate_dir.glob("*_gp_history.json"))',
        "satellite count shrank",
        "newest record moved backwards",
        'ln -sfn "$stage_dir" "$tmp_link"',
        'mv -Tf "$tmp_link" "$CURRENT_LINK"',
    ):
        assert required in text

    assert text.index("candidate_files = sorted(candidate_dir.glob") < text.index('mv -Tf "$tmp_link" "$CURRENT_LINK"')


def test_update_and_history_healthcheck_pings_use_credentials_not_unit_literals():
    """Healthchecks key flows via LoadCredential; unit files do not embed ping URLs."""
    update_service = (ROOT / "server/opengnss-update.service").read_text()
    history_service = (ROOT / "server/opengnss-history.service").read_text()
    update_script = (ROOT / "server/update.sh").read_text()
    history_script = (ROOT / "server/history-pull.sh").read_text()

    assert "LoadCredential=healthchecks-key:/etc/opengnss/healthchecks-key" in update_service
    assert "LoadCredential=healthchecks-key:/etc/opengnss/healthchecks-key" in history_service
    assert "hc-ping.com" not in update_service
    assert "hc-ping.com" not in history_service
    assert "https://hc-ping.com" in update_script
    assert "https://hc-ping.com" in history_script


@pytest.mark.parametrize("script, machine, reports_to", [
    ("update.sh", "opengnss", "server-update"), ("update.sh", "lima-opengnss", "server-update-lima-opengnss"),
    ("history-pull.sh", "opengnss", "server-history"), ("history-pull.sh", "lima-opengnss", None)])   # its own log only
def test_each_machine_reports_under_its_own_name(script, machine, reports_to):
    """With one name for two machines, a good run on one would hide a failure on the other."""
    text = (ROOT / "server" / script).read_text()
    ping = text[text.index("hc_ping() {"):]
    ping = ping[:ping.index("\n}\n") + 3]
    for mode, end in (("ok", "?create=1"), ("fail", "/fail?create=1")):
        ran = subprocess.run(["bash", "-c", f"""set -euo pipefail
uname() {{ echo {machine}; }}
curl() {{ echo "${{@: -1}}" >&2; }}
HC_BASE_URL=https://checks HEALTHCHECKS_KEY=key
{ping}
hc_ping {mode} words"""], capture_output=True, text=True, check=True)
        assert ran.stderr.split() == ([f"https://checks/key/{reports_to}{end}"] if reports_to else [])


@pytest.mark.parametrize("newest, state, reports", [
    ("live", {}, ["ping: ok"]),          # nothing newer on main
    ("untested", {}, []),                # a newer commit waits for its tests
    ("tested", {"skip": "new"}, []),     # it failed three times
    ("tested", {"hold": "new"}, [])])    # visitors went back from it
def test_a_run_with_nothing_to_do_says_that_all_is_well(tmp_path, newest, state, reports):
    """Without it a day with no release looks like an updater that has stopped, and the check alerts."""
    text = (ROOT / "server/update.sh").read_text()
    waiting = text[text.index("\nkeep_waiting() {"):text.index("\nswap_link() {")]
    waiting += text[text.index("\ncleared() {"):text.index("\nwatched_before() {")]
    decides = text[text.index("\nold_release=$("):text.index("\nrelease_dir=$(ensure_release_dir")]

    def git(*words):
        return subprocess.run(["git", "-C", tmp_path / "repo", "-c", "user.name=t", "-c", "user.email=t@t", *words],
                              capture_output=True, text=True, check=True).stdout.strip()

    (tmp_path / "repo").mkdir()
    git("init", "-q", "-b", "main")
    commits = {}
    for name in ("old", "new")[:1 if newest == "live" else 2]:
        (tmp_path / "repo/app.py").write_text(name)
        git("add", "app.py")
        git("commit", "-q", "-m", name)
        commits[name] = git("rev-parse", "HEAD")
    git("remote", "add", "origin", str(tmp_path / "repo"))
    (tmp_path / commits["old"]).mkdir()
    for link in ("current", "copy-a"):
        (tmp_path / link).symlink_to(tmp_path / commits["old"])
    for name, commit in state.items():
        (tmp_path / name).write_text(commits[commit] + "\n")
    before = {path.name for path in tmp_path.iterdir()}
    ran = subprocess.run(["bash", "-c", f"""set -euo pipefail
cd "$1"; APP_ROOT=$1 REPO_DIR=$1/repo CURRENT_LINK=$1/current live=a WAIT_MINUTES=60
SKIP_FILE=$1/skip HOLD_FILE=$1/hold WAITING_FILE=$1/waiting NO_TESTS='^README' TESTED_COMMIT=tested
tested() {{ cat >/dev/null; echo {commits["new" if newest == "tested" else "old"]}; }}
timeout() {{ shift; "$@"; }}; hc_ping() {{ echo "ping: $1"; }}; fail_update() {{ echo "failed: $1"; exit 1; }}
{waiting}
{decides}
echo goes on to an update""", "bash", tmp_path], capture_output=True, text=True)
    assert (ran.returncode, ran.stdout.splitlines()) == (0, reports), ran.stderr
    assert {path.name for path in tmp_path.iterdir()} - before <= {"waiting"}
    assert (tmp_path / "current").resolve().name == commits["old"]


def test_setup_script_migrates_to_repo_release_venv_current_layout():
    """setup.sh provisions repo/releases/venvs/current from an explicit reviewed commit."""
    text = (ROOT / "server/setup.sh").read_text()

    for required in (
        "SETUP_COMMIT=${2:?usage: setup.sh <tunnel-id> <commit>}",
        'REPO_DIR="$APP_ROOT/repo"',
        'RELEASES_DIR="$APP_ROOT/releases"',
        'VENV_ROOT="$APP_ROOT/venvs"',
        'CURRENT_LINK="$APP_ROOT/current"',
        "stop_update_unit() {   # unit name",
        'stop_update_unit opengnss-update.timer',
        'stop_update_unit opengnss-update.service',
        'if grep -qi "not loaded" <<<"$output"; then',
        'git -C "$REPO_DIR" remote set-url origin "$REPO"',
        'git -C "$REPO_DIR" cat-file -e "$SETUP_COMMIT^{commit}"',
        'git -C "$SETUP_SOURCE_ROOT/git" fetch -q --depth 1 "$REPO" "$SETUP_COMMIT"',
        'git -C "$SETUP_SOURCE_ROOT/git" archive FETCH_HEAD server | tar -x -C "$SETUP_SOURCE_ROOT"',
        "systemctl start opengnss-update.timer 2>/dev/null || true",
        'target_commit="$SETUP_COMMIT"',
        "req_hash=$(sha256sum",
        'runuser -u "$DEPLOY_USER" -- ln -sfn "$release_dir" "$current_tmp"',
        'runuser -u "$DEPLOY_USER" -- mv -Tf "$current_tmp" "$CURRENT_LINK"',
        "systemctl enable opengnss-update.timer",
        "systemctl start opengnss-update.timer",
    ):
        assert required in text

    assert 'git -C "$REPO_DIR" reset -q --hard origin/main' not in text
    assert 'git -C "$REPO_DIR" archive' not in text   # root never runs git in the deploy user's checkout
    assert '.venv/bin/pip" install -q -r "$APP/requirements.txt"' not in text
    assert "systemctl enable --now opengnss-dashboard opengnss-update.timer opengnss-history.timer" not in text
    assert 'if [ -d "$APP_ROOT/.venv" ] && [ ! -L "$APP_ROOT/.venv" ]; then' in text
    assert 'Legacy venv preserved at $APP_ROOT/.venv while services switch to /opt/opengnss/current.' in text
    assert 'rm -rf "$APP_ROOT/.venv"' not in text


def test_setup_script_records_the_consoles_release_and_moves_to_two_copies():
    """setup.sh records what the console runs, and starts the copies before the optional console."""
    text = (ROOT / "server/setup.sh").read_text()

    assert 'record_service_release "$CONSOLE_RELEASE_FILE" "$release_dir"' in text
    assert text.index("    opengnss-copies two") < text.index("systemctl restart opengnss-console")


@pytest.mark.parametrize("settings_before, was, starts", [
    (True, "enabled", True), (True, "disabled", False),   # turned off by a person: the standby
    (False, "disabled", True), (False, "", True)])        # it never had its settings, or this is the first setup
def test_setup_leaves_a_console_that_was_turned_off_alone(tmp_path, settings_before, was, starts):
    """Two machines hold the console's settings and one runs it: setup on the other must not start a second console."""
    lines = (ROOT / "server/setup.sh").read_text().splitlines()
    asks = next(i for i, line in enumerate(lines) if line.startswith("console_off="))
    puts = next(i for i, line in enumerate(lines) if "install -o opengnss-console" in line)
    tunnel = next(i for i, line in enumerate(lines) if "cloudflared service install" in line)
    # Asked before this run puts the settings in place; put in place last, so that a first setup cut short on the way
    # is not taken for a console a person turned off.
    assert asks < tunnel < puts
    first = next(i for i, line in enumerate(lines) if line.startswith('if [ "$console_off"'))
    block = lines[first:lines.index("fi", first) + 1]
    settings = tmp_path / "secrets.toml"
    if settings_before:
        settings.touch()
    script = "\n".join(["set -euo pipefail", 'CONSOLE_RELEASE_FILE=x release_dir=y', 'record_service_release() { :; }',
                        f'systemctl() {{ if [ "$1" = is-enabled ]; then echo "{was}"; [ "{was}" = enabled ]; else echo "did $1"; fi; }}',
                        *lines[asks:asks + 2], f"touch {settings}", *block])
    script = script.replace("/var/lib/opengnss-console/.streamlit/secrets.toml", str(settings))
    ran = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout
    assert ("did restart" in ran) is starts and ("stays off" in ran) is not starts


def test_setup_downloads_the_tunnel_for_the_machines_own_processor():
    """The e2-micro is amd64 and an Apple computer's virtual machine arm64; the package names end in the same words."""
    assert "cloudflared-linux-$(dpkg --print-architecture).deb" in (ROOT / "server/setup.sh").read_text()


def test_sudoers_file_has_only_the_expected_non_comment_rule():
    """The deploy user may start, stop and reload the two copies by name and restart the console: nothing else, no wildcard."""
    lines = (ROOT / "server/opengnss-deploy.sudoers").read_text().splitlines()
    rules = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]

    assert rules == [
        "opengnss-deploy ALL=(root) NOPASSWD: "
        + ", ".join(f"/usr/bin/systemctl {verb} opengnss-dashboard@{copy}" for copy in "ab" for verb in ("start", "stop", "reload"))
        + ", /usr/bin/systemctl restart opengnss-console"
    ]


def test_orbit_history_workflow_pushes_only_from_the_archive_checkout():
    """orbit-history.yml stays read-only on this repository and pushes only inside the archive checkout."""
    text = (ROOT / ".github" / "workflows" / "orbit-history.yml").read_text()
    assert re.search(r"permissions:\s*\n\s*contents:\s*read\b", text)

    for block in text.split("\n      - name: "):
        if "git push" in block:
            assert "working-directory: archive" in block


def test_repository_data_folder_has_no_tracked_public_orbit_history_or_tle_json():
    """No public data/*_gp_history.json or data/*_tles.json files remain tracked."""
    listed = subprocess.run(
        ["git", "ls-files", "data"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    forbidden = [path for path in listed if path.endswith("_gp_history.json") or path.endswith("_tles.json")]
    assert forbidden == []


def test_history_pull_script_first_run_follows_fetch_validate_publish_path():
    """First run clone still continues into fetch, validate, and atomic publish."""
    text = (ROOT / "server/history-pull.sh").read_text()

    assert 'if [ ! -d "$ARCHIVE_DIR/.git" ]; then' in text
    assert 'git clone --quiet --depth 1 --filter=blob:none --sparse "$REMOTE" "$ARCHIVE_DIR"' in text
    assert 'git -C "$ARCHIVE_DIR" remote set-url origin "$REMOTE"' in text
    assert 'git -C "$ARCHIVE_DIR" fetch --quiet --depth 1 --filter=blob:none origin' in text
    assert "exit 0" not in text
    assert 'cp -a "$ARCHIVE_DIR/$SPARSE_PATH" "$stage_dir/orbits/space-track-history"' in text
    assert 'mv -Tf "$tmp_link" "$CURRENT_LINK"' in text


def test_history_pull_script_cleans_failed_stage_and_keeps_previous_snapshot():
    """Failure paths remove stage dirs; successful swaps keep previous snapshot and prune older ones."""
    text = (ROOT / "server/history-pull.sh").read_text()

    assert 'stage_dir=""' in text
    assert "published=0" in text
    assert "cleanup_history()" in text
    assert 'if [ -n "$stage_dir" ] && [ "$published" -eq 0 ] && [ -d "$stage_dir" ]; then' in text
    assert "trap cleanup_history EXIT" in text
    assert "prune_old_snapshots()" in text
    assert "seen_previous=0" in text
    assert '[ "$seen_previous" -eq 0 ] && continue' in text
    assert "published=1" in text
    assert 'prune_old_snapshots "$stage_dir" "$live_target"' in text


def test_infrastructure_doc_matches_setup_and_console_restart_rules():
    """Infrastructure docs stay aligned with setup usage and console restart predicate."""
    text = (ROOT / "docs/infrastructure.md").read_text()

    assert "sudo bash /tmp/setup.sh <id> <setup-commit>" in text
    assert "sudo bash -s <tunnel-id> <sha>" in text
    assert "The console restarts on every deploy except commits that only touch `tests/` and/or `cloudflare/`." in text


def test_venvs_are_built_where_they_live_and_marked_ready():
    """A venv's launchers name its own path, so one built elsewhere and moved cannot start Streamlit (16 Dec: the
    dashboard failed with 203/EXEC after setup moved a venv). Both scripts build in place and mark it ready only once
    Streamlit starts from it."""
    for name in ("update.sh", "setup.sh"):
        text = (ROOT / "server" / name).read_text()
        assert ".ready" in text and "streamlit\" version" in text, name
        assert ".venv-$req_hash" not in text, name   # no build folder that is then moved
