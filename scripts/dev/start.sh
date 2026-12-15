#!/bin/sh
# Starts or continues work on an issue, so a contributor or an agent runs one command instead of searching for existing work and
# making a worktree by hand. It looks for the issue's branches (local and on origin, <type>/<n>-<slug>), the worktrees they sit in,
# stashes and open pull requests, and continues the work it finds; otherwise it makes a worktree next to the checkout
# (../<repo>.worktrees/<type>-<n>-<slug>) on a new <type>/<n>-<slug> branch from origin/dev. The type comes from --type, else from
# the issue's Conventional Commits title prefix (feat, fix, ci...), else from its label (bug is fix, enhancement is feat,
# documentation is docs); the slug from the title. Reports go to stderr; stdout is the worktree path alone.
# Usage: sh scripts/dev/start.sh <n> [--type <type>]
#        sh scripts/dev/start.sh --new "<type>(<scope>): <title>" --body-file <file>   (files the issue first)
set -eu
n=
type=
new=
body=
while [ $# -gt 0 ]; do
    case $1 in
        --type) type=$2; shift 2 ;;
        --new) new=$2; shift 2 ;;
        --body-file) body=$2; shift 2 ;;
        -*) echo "start.sh: unknown option $1" >&2; exit 2 ;;
        *) n=$1; shift ;;
    esac
done
cd "$(git rev-parse --path-format=absolute --git-common-dir)/.."
main=$(pwd)
root=$(dirname "$main")/$(basename "$main").worktrees

if [ -n "$new" ]; then
    [ -f "$body" ] || { echo "start.sh: --new needs --body-file <file> with the issue's description" >&2; exit 2; }
    n=$(gh issue create --title "$new" --body-file "$body" | sed -n 's|.*/issues/\([0-9][0-9]*\)$|\1|p')
    [ -n "$n" ] || { echo "start.sh: gh issue create printed no issue url" >&2; exit 1; }
    echo "start.sh: filed #$n" >&2
fi
case $n in '' | *[!0-9]*) echo "usage: sh scripts/dev/start.sh <n> | --new <title> --body-file <file>" >&2; exit 2 ;; esac

git fetch -q --prune origin

# why: report what a person may have left, without acting on it: a stash or a pull request is not this script's to apply or close
gh pr list --state open --json number,headRefName,url | jq -r --arg n "$n" '.[] | select(.headRefName | test("^[a-z]+/" + $n + "-")) | "start.sh: open pull request \(.url) (\(.headRefName))"' >&2
git stash list | grep -E "[a-z]+/$n-" | sed 's/^/start.sh: stash /' >&2 || true

worktree_of() {
    git worktree list --porcelain | awk -v ref="branch refs/heads/$1" '/^worktree / { p = substr($0, 10) } $0 == ref { print p }'
}

branch=$(git for-each-ref --format='%(refname:short)' "refs/heads/*/$n-*" | head -n 1)
if [ -n "$branch" ]; then
    path=$(worktree_of "$branch")
    if [ -n "$path" ]; then
        echo "start.sh: #$n continues in $path ($branch)" >&2
        echo "$path"
        exit 0
    fi
    path=$root/$(printf '%s' "$branch" | tr / -)
    git worktree add -q "$path" "$branch"
    echo "start.sh: #$n continues on $branch" >&2
else
    remote=$(git for-each-ref --format='%(refname:short)' "refs/remotes/origin/*/$n-*" | head -n 1)
    if [ -n "$remote" ]; then
        branch=${remote#origin/}
        path=$root/$(printf '%s' "$branch" | tr / -)
        git worktree add -q --track -b "$branch" "$path" "$remote"
        echo "start.sh: #$n continues on $remote" >&2
    else
        issue=$(gh issue view "$n" --json title,state,labels)
        [ "$(printf '%s' "$issue" | jq -r .state)" = OPEN ] || { echo "start.sh: #$n is not open" >&2; exit 1; }
        title=$(printf '%s' "$issue" | jq -r .title)
        if [ -z "$type" ]; then
            type=$(printf '%s' "$title" | sed -n 's/^\([a-z][a-z]*\)\(([^()]*)\)\{0,1\}!\{0,1\}: .*/\1/p')
            case $type in
                build | chore | ci | docs | feat | fix | perf | refactor | revert | style | test) ;;
                *)
                    # why: an issue titled in plain words still has a label that says what kind of change it is
                    case $(printf '%s' "$issue" | jq -r '[.labels[].name] | join(" ")') in
                        *bug*) type=fix ;;
                        *enhancement*) type=feat ;;
                        *documentation*) type=docs ;;
                        *) echo "start.sh: the title of #$n is not Conventional Commits and it has no bug, enhancement or documentation label ($title); pass --type <type>" >&2; exit 1 ;;
                    esac
                    ;;
            esac
        fi
        # why: the words that carry the meaning, at most four, as in feat/12-seek-by-chapter
        # why: only a Conventional Commits prefix is dropped; with --type the title may hold a colon of its own
        words=$(printf '%s' "$title" | sed 's/^[a-z][a-z]*\(([^()]*)\)\{0,1\}!\{0,1\}: //')
        slug=$(printf '%s' "$words" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9' '\n' |
            grep -vxE 'a|an|the|to|of|and|or|for|in|on|by|with|it|its|is|from|into|at|as|' | head -n 4 | paste -sd - -)
        [ -n "$slug" ] || { echo "start.sh: the title of #$n leaves no word for the branch name ($title)" >&2; exit 1; }
        branch=$type/$n-$slug
        path=$root/$type-$n-$slug
        git worktree add -q --no-track -b "$branch" "$path" origin/dev
        echo "start.sh: #$n starts on $branch from origin/dev" >&2
    fi
fi
echo "$path"
