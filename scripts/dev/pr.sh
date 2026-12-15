#!/bin/sh
# Pushes the current branch and opens its pull request, so a contributor or an agent runs one command. A branch that has an open
# pull request is only pushed. Otherwise it opens a draft into dev, titled like the issue in the branch name (<type>/<n>-<slug>)
# unless --title names one, with the body from --body-file and "Closes #n" first when the body does not already close or fix #n.
# The body ends with the line that says which tool generated it, if one did (AGENTS.md); the script does not add it. Prints the pull
# request's url, and on stderr the review tier of the pushed head with the reviewer agent to run (scripts/dev/review-tier.sh, which
# also labels it review:<tier>).
# Usage: sh scripts/dev/pr.sh [--title <title>] [--body-file <file>]   (--body-file is needed for a new pull request)
set -eu
here=$(dirname "$0")
title=
body=
while [ $# -gt 0 ]; do
    case $1 in
        --title) title=$2; shift 2 ;;
        --body-file) body=$2; shift 2 ;;
        *) echo "pr.sh: unknown argument $1" >&2; exit 2 ;;
    esac
done
branch=$(git symbolic-ref --short -q HEAD) || { echo "pr.sh: HEAD is detached; switch to the work branch" >&2; exit 1; }
n=$(printf '%s' "$branch" | sed -n 's|^[a-z]*/\([0-9][0-9]*\)-.*|\1|p')
[ -n "$n" ] || { echo "pr.sh: $branch is not a <type>/<n>-<slug> branch (never dev or main)" >&2; exit 1; }

open=$(gh pr list --head "$branch" --state open --json number,url,baseRefName)
existing=$(printf '%s' "$open" | jq -r '.[0].url // empty')
[ -n "$existing" ] || [ -f "$body" ] || { echo "pr.sh: a new pull request needs --body-file <file>" >&2; exit 1; }
git push -q -u origin "$branch"
# tier <url> <base>: the review tier of the pushed head against its base, on stderr; read from git, since GitHub's diff can lag a push
# just made. A failure only warns, since finish.sh recomputes it
tier() {
    git fetch -q origin "$2" 2> /dev/null || true
    sh "$here/review-tier.sh" --label "${1##*/}" "origin/$2...HEAD" >&2 ||
        echo "pr.sh: no review tier; run sh scripts/dev/review-tier.sh --pr ${1##*/}" >&2
}
if [ -n "$existing" ]; then
    echo "$existing"
    tier "$existing" "$(printf '%s' "$open" | jq -r '.[0].baseRefName // "dev"')"
    exit 0
fi

issue=$(gh issue view "$n" --json title)
[ -n "$title" ] || title=$(printf '%s' "$issue" | jq -r .title)
base=dev
text=$(mktemp)
trap 'rm -f "$text"' EXIT
if grep -Eqi "(close[sd]?|fix(e[sd])?|resolve[sd]?) #$n([^0-9]|$)" "$body"; then
    cat "$body" > "$text"
else
    { printf 'Closes #%s\n\n' "$n"; cat "$body"; } > "$text"
fi
url=$(gh pr create --base "$base" --draft --title "$title" --body-file "$text")
echo "$url"
tier "$url" "$base"
