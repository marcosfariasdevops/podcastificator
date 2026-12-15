#!/bin/sh
# why: scripts/dev/review-tier.sh decides whether a pull request gets a review and which one, and finish.sh merges a skip head
# without one, so a path that needs a review must never come out as skip
# Usage: sh scripts/dev/tests/review-tier-test.sh
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"
# shellcheck disable=SC2154 # scripts comes from lib.sh
tier=$scripts/dev/review-tier.sh

# change <path> [<old line> <new line>]: a unified diff of one file, as git diff and gh pr diff print it
change() {
    printf 'diff --git a/%s b/%s\n--- a/%s\n+++ b/%s\n@@ -1 +1 @@\n-%s\n+%s\n' "$1" "$1" "$1" "$1" "${2:-old}" "${3:-new}"
}

# tier_of <diff>: the tier= line review-tier.sh prints for the diff
tier_of() {
    printf '%s\n' "$1" | sh "$tier" - | sed -n 's/^tier=//p'
}

# is <name> <diff> <tier>
is() {
    expect "$1 is $3" [ "$(tier_of "$2")" = "$3" ]
}

is "an empty diff" "" skip
is "a topic doc" "$(change docs/testing.md)" skip
is "a feature plan" "$(change docs/features/a.md)" skip
is "the README" "$(change README.md)" skip
is "the changelog" "$(change CHANGELOG.md)" skip
is "the contributing guide" "$(change CONTRIBUTING.md)" skip
is "an issue template" "$(change .github/ISSUE_TEMPLATE/bug_report.yml)" skip
is "the pull request template" "$(change .github/pull_request_template.md)" skip

is "the root AGENTS.md" "$(change AGENTS.md)" light
is ".github/AGENTS.md" "$(change .github/AGENTS.md)" light
is "CLAUDE.md" "$(change CLAUDE.md)" light
is "the Serena setup" "$(change .serena/project.yml)" light
is "a Claude Code command" "$(change .claude/commands/a.md)" light
is "a dev script" "$(change scripts/dev/start.sh)" light
is "a dev script test" "$(change scripts/dev/tests/lib.sh)" light
is "a test" "$(change tests/test_split.py)" light
is "conftest" "$(change tests/conftest.py)" light
is ".gitignore" "$(change .gitignore)" light
is "the licence" "$(change LICENSE)" light
is "a dev tool" "$(change scripts/status.py)" light

is "a module" "$(change src/podcastificator/cutlist.py)" standard
is "the web UI page" "$(change src/podcastificator/webui.html)" standard
is "a format" "$(change src/podcastificator/formats/a.yaml)" standard
is "an unknown root file" "$(change foo.bin)" standard

is "a workflow" "$(change .github/workflows/ci.yml)" deep
is "an action" "$(change .github/actions/a/action.yml)" deep
is "finish.sh" "$(change scripts/dev/finish.sh)" deep
is "pr.sh" "$(change scripts/dev/pr.sh)" deep
is "review-tier.sh itself" "$(change scripts/dev/review-tier.sh)" deep
is "the release notes script" "$(change scripts/release_notes.py)" deep
is "the Flatpak dependency script" "$(change scripts/flatpak_deps.py)" deep
is "the Flatpak manifest" "$(change packaging/flatpak/io.github.marcosfariasdevops.Podcastificator.yml)" deep
is "pyproject.toml" "$(change pyproject.toml)" deep
is "the lock file" "$(change uv.lock)" deep
is "SECURITY.md" "$(change SECURITY.md)" deep
is "the Claude Code settings" "$(change .claude/settings.json)" deep
is "a Claude Code hook" "$(change .claude/hooks/guard.sh)" deep
is "a reviewer agent" "$(change .claude/agents/reviewer-light.md)" deep
is "the path guard" "$(change src/podcastificator/config.py)" deep
is "the web server" "$(change src/podcastificator/webui.py)" deep
is "the folder portal" "$(change src/podcastificator/portal.py)" deep
is "the settings file" "$(change src/podcastificator/settings.py)" deep
is "the Ollama setup" "$(change src/podcastificator/localai.py)" deep
is "the AI provider" "$(change src/podcastificator/aiprovider.py)" deep

# A diff it cannot read is code, never skip
is "a coloured diff" "$(printf '\033[1;37mdiff --git a/docs/a.md b/docs/a.md\033[m\n')" standard
is "a path with a space" "$(printf 'diff --git a/src/x.md docs/y.py b/src/x.md docs/y.py\n')" standard
is "a quoted path" "$(printf 'diff --git "a/docs/a\\tb.md" "b/docs/a\\tb.md"\n')" standard
is "text with no diff header" "+ some line" standard

is "docs and code" "$(change docs/testing.md; change src/podcastificator/cutlist.py)" standard
is "code and a workflow" "$(change src/podcastificator/cutlist.py; change .github/workflows/ci.yml)" deep
is "a doc moved into code" "$(printf 'diff --git a/docs/a.md b/src/podcastificator/a.py\nrename from docs/a.md\nrename to src/podcastificator/a.py\n')" standard
is "code moved into a doc" "$(printf 'diff --git a/src/podcastificator/a.py b/docs/a.md\nrename from src/podcastificator/a.py\nrename to docs/a.md\n')" standard

out=$(printf '%s\n' "$(change AGENTS.md; change docs/testing.md)" | sh "$tier" -)
expect "light names reviewer-light" has "$out" "agent=reviewer-light"
expect "the reason names the deciding path" has "$out" "reason=AGENTS.md"
expect "standard names reviewer" has "$(printf '%s\n' "$(change src/podcastificator/cutlist.py)" | sh "$tier" -)" "agent=reviewer
"
expect "deep names reviewer-deep" has "$(printf '%s\n' "$(change SECURITY.md)" | sh "$tier" -)" "agent=reviewer-deep"
out=$(printf '%s\n' "$(change docs/testing.md)" | sh "$tier" -)
expect "skip names no agent" has "$out" "agent=
"

# A git range reads the diff from git
new_repo
mkdir -p docs && echo a > docs/a.md && git add docs && git commit -q -m "docs: a"
expect "a git range is read from git" [ "$(sh "$tier" HEAD~1..HEAD | sed -n 's/^tier=//p')" = skip ]

# --pr reads gh pr diff and labels the pull request with its tier; a failed label does not fail it
new_repo
gh_rule 0 'pr diff 9*' "printf '%s\n' '$(change src/podcastificator/cutlist.py)'"
gh_rule 0 'pr edit 9 *' "true"
out=$(sh "$tier" --pr 9) && code=0 || code=$?
expect "--pr exits 0" [ "$code" = 0 ]
expect "--pr asks gh for a diff without colour" gh_called 'pr diff 9 --color=never'
expect "--pr prints the tier" has "$out" "tier=standard"
expect "--pr labels the pull request with its tier" gh_called 'pr edit 9 *--add-label review:standard*'
new_repo
gh_rule 0 'pr diff 9*' "printf '%s\n' '$(change docs/testing.md)'"
gh_rule 1 'pr edit 9 *' "echo 'label not found' >&2"
sh "$tier" --pr 9 > /dev/null 2>&1 && code=0 || code=$?
expect "a failed label still exits 0" [ "$code" = 0 ]
new_repo
gh_rule 0 'pr diff 9*' "true"
gh_rule 0 'pr edit 9 *' "true"
expect "an empty pull request diff is standard" has "$(sh "$tier" --pr 9)" "tier=standard"

# --label labels a pull request with the tier of a git range, for pr.sh right after a push, before GitHub has the new head
new_repo
mkdir -p docs && echo a > docs/a.md && git add docs && git commit -q -m "docs: a"
gh_rule 0 'pr edit 9 *' "true"
expect "--label prints the range's tier" has "$(sh "$tier" --label 9 HEAD~1..HEAD)" "tier=skip"
expect "--label labels the pull request" gh_called 'pr edit 9 *--add-label review:skip*'
expect "--label reads no pull request diff" ! gh_called 'pr diff*'

finish_tests
