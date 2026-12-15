#!/bin/sh
# Finishes a pull request, so a contributor or an agent runs one command instead of merging and cleaning up by hand:
# - open: a pull request in conflict with its base (dev) stops it with an error (auto-merge never merges one); otherwise, when it is
#   ready and either its head's review tier is skip (the base's scripts/dev/review-tier.sh) or the latest review by its author's
#   account on its head says "Verdict: approve" at that tier or above, queues GitHub auto-merge, which merges once the required
#   check passes; a "risk high" verdict only labels it risk:high. Anything else stops, and the script says why
# - merged: removes the branch's worktree when it is clean, deletes the local branch when it is in its base on origin, fast-forwards
#   local dev (never switching a checkout) and closes the issue the branch is named after and any issue the pull request closes that
#   is still open, since GitHub closes issues only on a merge into the default branch (main), not into dev
# --sweep does the merged clean-up, offline of GitHub, for every local branch whose remote branch is gone (GitHub deletes it on merge)
# and which is in origin/dev. A dirty worktree, a commit after the merge and the main checkout's branch are kept and reported; that
# makes a run for one pull request exit 1, while --sweep still exits 0.
# Usage: sh scripts/dev/finish.sh [<pr>] [--wait]   (default: the current branch's pull request; --wait: after queuing auto-merge,
#                                                     wait until it merged and clean up; FINISH_INTERVAL seconds between polls, 30)
#        sh scripts/dev/finish.sh --sweep
set -eu
interval=${FINISH_INTERVAL:-30}
timeout=${FINISH_TIMEOUT:-3600}
pr=
wait=
sweep=
for arg; do
    case $arg in
        --wait) wait=1 ;;
        --sweep) sweep=1 ;;
        -*) echo "finish.sh: unknown option $arg" >&2; exit 2 ;;
        *) pr=$arg ;;
    esac
done
[ -n "$pr" ] || [ -n "$sweep" ] || pr=$(gh pr view --json number | jq -r .number)
caller=$(pwd -P)
# why: run from the main checkout, since the worktree it may remove can be the current directory
cd "$(git rev-parse --path-format=absolute --git-common-dir)/.."
main=$(pwd)
kept=

keep() {
    echo "finish.sh: kept $1" >&2
    kept=1
}

# clean_up <branch> <base>...: its worktree and the branch itself, when both are safe to delete (the branch is in one of the bases)
clean_up() {
    branch=$1
    shift
    # why: the integration branches are never a work branch to delete; the release pull request has dev as its head
    case $branch in dev | main) return 0 ;; esac
    git show-ref --verify --quiet "refs/heads/$branch" || return 0
    in=
    for base; do
        if git merge-base --is-ancestor "$branch" "$base"; then in=1; break; fi
    done
    if [ -z "$in" ]; then
        keep "$branch: it has commits that are not in $*"
        return 0
    fi
    path=$(git worktree list --porcelain | awk -v ref="branch refs/heads/$branch" '/^worktree / { p = substr($0, 10) } $0 == ref { print p }')
    if [ "$path" = "$main" ]; then
        keep "$branch: the main checkout is on it (switch it to dev, then run this again)"
        return 0
    fi
    if [ -n "$path" ]; then
        if [ -n "$(git -C "$path" status --porcelain)" ]; then
            keep "$branch and $path: the worktree has uncommitted changes"
            return 0
        fi
        git worktree remove "$path"
        echo "finish.sh: removed $path"
        # why: a script cannot move its caller's shell out of the directory it just removed, so it says where to go
        case $caller/ in "$path"/*) echo "finish.sh: your shell was in $path; cd $main" ;; esac
    fi
    git branch -q -D "$branch"
    echo "finish.sh: deleted $branch"
}

# update_dev: local dev to origin/dev, fast-forward only, in whichever checkout has it
update_dev() {
    path=$(git worktree list --porcelain | awk '/^worktree / { p = substr($0, 10) } $0 == "branch refs/heads/dev" { print p }')
    if [ -n "$path" ]; then
        git -C "$path" merge -q --ff-only origin/dev || keep "dev: it cannot fast-forward to origin/dev in $path"
    elif git show-ref --verify --quiet refs/heads/dev; then
        git fetch -q . origin/dev:dev || keep "dev: it cannot fast-forward to origin/dev"
    fi
}

if [ -n "$sweep" ]; then
    git fetch -q --prune origin
    # why: a for loop, not a pipe into while, so keep() sets kept in this shell; branch names hold no spaces
    for branch in $(git for-each-ref --format='%(refname:short) %(upstream:track)' refs/heads | sed -n 's/ \[gone\]$//p'); do
        # why: clean_up itself skips dev and main
        clean_up "$branch" origin/dev
    done
    update_dev
    # why: a branch kept on a sweep is reported, not a failure: an unmerged gone branch is someone's choice to keep
    exit 0
fi

# rank <tier>: review tiers in order, so an approval at a lower tier than the head's does not count
rank() {
    case $1 in skip) echo 0 ;; light) echo 1 ;; deep) echo 3 ;; *) echo 2 ;; esac
}

view() {
    gh pr view "$pr" --json number,state,isDraft,author,baseRefName,headRefName,headRefOid,reviews,statusCheckRollup,mergeStateStatus,closingIssuesReferences
}

# conflict: exit 1 when the pull request is in conflict with its base, since auto-merge never merges it then
conflict() {
    [ "$(printf '%s' "$json" | jq -r .mergeStateStatus)" = DIRTY ] || return 0
    echo "finish.sh: #$pr is in conflict with $base; merge $base into its branch, resolve, push, and run this again" >&2
    exit 1
}
json=$(view)
state=$(printf '%s' "$json" | jq -r .state)
base=$(printf '%s' "$json" | jq -r '.baseRefName // "dev"')

if [ "$state" = OPEN ]; then
    if [ "$(printf '%s' "$json" | jq -r .isDraft)" = true ]; then
        echo "finish.sh: #$pr is a draft; mark it ready once the review findings are applied (gh pr ready $pr)" >&2
        exit 1
    fi
    # why: only the author's account posts the reviewer's verdict; a review by anyone else must not open the merge
    verdict=$(printf '%s' "$json" | jq -r '.headRefOid as $head | .author.login as $me | ([.reviews[] | select(.author.login == $me)] | last) // {}
        | select(.commit.oid == $head) | .body | split("\n")[0]')
    # why: the base's copy of review-tier.sh decides, so a pull request that changes it never decides its own review; without one, or
    # with a diff it cannot read, the head counts as code
    git fetch -q origin "$base" 2> /dev/null || true
    tier=$(git show "origin/$base:scripts/dev/review-tier.sh" 2> /dev/null | sh -s -- --pr "$pr" 2> /dev/null | sed -n 's/^tier=//p')
    [ -n "$tier" ] || tier=standard
    case $verdict in
        "Verdict: approve"*)
            # why: a verdict without a tier predates the tiers, when every review was a standard one
            reviewed=$(printf '%s' "$verdict" | sed -n 's/.*tier \([a-z]*\).*/\1/p')
            if [ "$(rank "${reviewed:-standard}")" -lt "$(rank "$tier")" ]; then
                agent=reviewer-$tier
                [ "$tier" != standard ] || agent=reviewer
                echo "finish.sh: #$pr was approved at tier ${reviewed:-standard}, but its head is $tier; run $agent" >&2
                exit 1
            fi
            ;;
        "Verdict: request changes"*) echo "finish.sh: #$pr has findings to fix first: $verdict" >&2; exit 1 ;;
        "")
            if [ "$tier" != skip ]; then
                agent=reviewer-$tier
                [ "$tier" != standard ] || agent=reviewer
                echo "finish.sh: #$pr has no review of its head, whose tier is $tier (the base's review-tier.sh); run $agent" >&2
                exit 1
            fi
            ;;
        *) echo "finish.sh: #$pr has a review whose first line is not a verdict: $verdict" >&2; exit 1 ;;
    esac
    # why: risk no longer holds the merge for a person, since one person makes every change; the label shows it in the list
    case $verdict in
        *"risk high"*) gh pr edit "$pr" --add-label risk:high > /dev/null 2>&1 || echo "finish.sh: could not label #$pr risk:high" >&2 ;;
        *"risk low"*) gh pr edit "$pr" --remove-label risk:high > /dev/null 2>&1 || true ;;
    esac
    conflict
    # why: auto-merge stays queued across pushes; tying it to the reviewed head keeps a later, unreviewed push from merging
    gh pr merge "$pr" --auto --merge --match-head-commit "$(printf '%s' "$json" | jq -r .headRefOid)"
    echo "finish.sh: auto-merge queued for #$pr; GitHub merges it once the check passes"
    [ -n "$wait" ] || { echo "finish.sh: run sh scripts/dev/finish.sh $pr again once it merged, to clean up"; exit 0; }
    waited=0
    while [ "$state" = OPEN ]; do
        # why: auto-merge never fires on a failed check, so waiting on would never end
        if printf '%s' "$json" | jq -e '[.statusCheckRollup[] | .conclusion // .state] | any(. == "FAILURE" or . == "CANCELLED" or . == "ERROR")' > /dev/null; then
            echo "finish.sh: a check of #$pr failed, so it will not merge; see gh pr checks $pr" >&2
            exit 1
        fi
        conflict
        [ "$waited" -lt "$timeout" ] || { echo "finish.sh: #$pr did not merge within $timeout s; auto-merge stays queued" >&2; exit 1; }
        sleep "$interval"
        waited=$((waited + interval))
        json=$(view)
        state=$(printf '%s' "$json" | jq -r .state)
    done
fi

if [ "$state" != MERGED ]; then
    echo "finish.sh: #$pr is $state, not merged; nothing was cleaned up" >&2
    exit 1
fi
git fetch -q --prune origin
head=$(printf '%s' "$json" | jq -r .headRefName)
clean_up "$head" "origin/$base"
update_dev
issues=$(printf '%s' "$json" | jq -r '.closingIssuesReferences[].number')
# why: GitHub closes issues only for a pull request into the default branch (main); one into dev closes the issue its branch is named after
own=$(printf '%s' "$head" | sed -n 's|^[a-z]*/\([0-9][0-9]*\)-.*|\1|p')
[ "$head" = dev ] || [ -z "$own" ] || issues="$issues
$own"
for issue in $(printf '%s\n' "$issues" | sort -u); do
    if [ "$(gh issue view "$issue" --json state | jq -r .state)" = OPEN ]; then
        gh issue close "$issue" --comment "Done in #$pr."
        echo "finish.sh: closed #$issue"
    fi
done
[ -z "$kept" ] || exit 1
