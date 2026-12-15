#!/bin/sh
# Shared by the scripts/dev tests (sourced): a throwaway repository with a bare origin, a fake gh that answers from rules, and
# expect(). A rule's answer is shell code, run with gh's arguments, so it can print JSON, read a file gh was given, or change state
# (a file under $FAKE_GH) for the next call.
set -eu
# why: run from a git hook, GIT_DIR and friends point at the real repository, and git init --bare here then rewrote its config
# shellcheck disable=SC2046 # one name per word
unset $(git rev-parse --local-env-vars)
# shellcheck disable=SC2034 # read by the test files that source this one
scripts=$(cd "$(dirname "$0")/../.." && pwd)
failed=0
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export FAKE_GH="$tmp/gh"
mkdir -p "$FAKE_GH/bin"
cat > "$FAKE_GH/bin/gh" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >> "$FAKE_GH/calls"
i=0
while IFS= read -r line; do
    i=$((i + 1))
    # shellcheck disable=SC2254 # the rule is a glob on purpose
    case "$*" in ${line#* }) sh "$FAKE_GH/answer.$i" "$@"; exit "${line%% *}" ;; esac
done < "$FAKE_GH/rules"
echo "fake gh: no rule for: $*" >&2
exit 99
EOF
chmod +x "$FAKE_GH/bin/gh"
PATH="$FAKE_GH/bin:$PATH"
export PATH GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t

# gh_rule <exit code> <glob on the arguments> <shell code that prints the answer>; the first matching rule answers
gh_rule() {
    n=$(($(wc -l < "$FAKE_GH/rules") + 1))
    printf '%s\n' "$3" > "$FAKE_GH/answer.$n"
    printf '%s %s\n' "$1" "$2" >> "$FAKE_GH/rules"
}

# gh_called <glob>: some gh call matched
gh_called() {
    while IFS= read -r call; do
        # shellcheck disable=SC2254
        case "$call" in $1) return 0 ;; esac
    done < "$FAKE_GH/calls"
    return 1
}

# new_repo: an empty fake gh, and $tmp/origin.git with dev and main, cloned at $repo on dev; works from $repo
new_repo() {
    rm -rf "$tmp/origin.git" "$tmp/repo" "$tmp/wt"
    : > "$FAKE_GH/rules"
    : > "$FAKE_GH/calls"
    git init -q --bare -b dev "$tmp/origin.git"
    repo=$tmp/repo
    git init -q -b dev "$repo"
    cd "$repo"
    git config commit.gpgsign false
    git config core.hooksPath /dev/null
    git remote add origin "$tmp/origin.git"
    git commit -q --allow-empty -m "chore: start"
    git push -q -u origin dev
    git push -q origin dev:main
}

# merged_branch <branch> [<worktree path>]: a branch with one commit, pushed and merged into origin/dev
merged_branch() {
    if [ -n "${2:-}" ]; then
        git worktree add -q -b "$1" "$2" dev
        git -C "$2" commit -q --allow-empty -m "chore: work on $1"
    else
        git branch "$1" dev
        git commit -q --allow-empty -m "chore: work on $1" && git branch -f "$1" HEAD && git reset -q --hard HEAD~1
    fi
    git push -q -u origin "$1"
    git merge -q --no-ff -m "Merge $1" "$1"
    git push -q origin dev
}

# expect <what> [!] <command...>: the command succeeds (with !, fails)
expect() {
    what=$1
    shift
    want=0
    [ "$1" != "!" ] || { want=1; shift; }
    "$@" && got=0 || got=1
    [ "$got" = "$want" ] || { echo "FAIL $what"; failed=1; }
}

# has <text> <part>: the text holds the part
has() {
    case $1 in *"$2"*) return 0 ;; esac
    return 1
}

# finish_tests: the exit status of the whole test file
finish_tests() {
    [ "$failed" = 0 ] && echo "$(basename "$0"): passed"
    return "$failed"
}
