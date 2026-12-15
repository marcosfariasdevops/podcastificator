#!/bin/sh
# Decides which review a pull request gets, from the paths its diff touches, so every tool and finish.sh read the same answer:
# skip (docs, issue templates), light (agent rules and setup, dev scripts, tests, repository files), standard (code, and any path it
# does not know) or deep (the gate and release setup, packaging and its sandbox permissions, dependencies, and the code that guards
# paths, the web server, the AI provider keys and the Ollama install). The highest tier of any path wins.
# Prints three lines: tier=<tier>, agent=<the reviewer agent to run, empty for skip> and reason=<the deciding path>: <why>. A diff it
# cannot read (colour, a quoted path or one with a space, no diff header, an empty pull request diff) counts as code.
# Usage: sh scripts/dev/review-tier.sh [--label <n>] <git range> | -   (-: a unified diff on stdin)
#        sh scripts/dev/review-tier.sh --pr <n>   (gh pr diff)
# --pr and --label label pull request <n> review:<tier>, which only warns when it fails
set -euf

usage() {
    echo "usage: $0 [--label <n>] <git range> | - | --pr <n>" >&2
    exit 2
}
pr=''
label=''
source=''
while [ $# -gt 0 ]; do
    case $1 in
        --pr) pr=$2 label=$2; shift 2 ;;
        --label) label=$2; shift 2 ;;
        *) [ -z "$source" ] || usage; source=$1; shift ;;
    esac
done
if [ -n "$pr" ]; then
    # why: gh colours its output when the environment forces a terminal, and a coloured header would read as no path at all
    diff=$(gh pr diff "$pr" --color=never) || { echo "review-tier.sh: cannot read the diff of #$pr" >&2; exit 1; }
    # why: a pull request always changes something, so an empty diff means GitHub did not answer it
    [ -n "$diff" ] || diff="unreadable: empty"
elif [ "$source" = - ]; then
    diff=$(cat)
elif [ -n "$source" ]; then
    diff=$(git diff --no-color --no-ext-diff --no-renames --src-prefix=a/ --dst-prefix=b/ "$source")
else
    usage
fi

# The paths of the diff, both sides of a rename, and "unreadable" for a diff it cannot read
paths=$(printf '%s\n' "$diff" | awk '
    /\033/ { unreadable = 1 }
    /[^ \t]/ { text = 1 }
    /^diff --git / {
        headers = 1
        if (NF != 4 || $3 !~ /^a\// || $4 !~ /^b\// || index($0, "\"")) { unreadable = 1; next }
        a = substr($3, 3); b = substr($4, 3)
        print a; if (b != a) print b
    }
    END { if (unreadable || (text && !headers)) print "unreadable" }')

# tier_of <path>: "<rank> <tier> <why>", rank 0 to 3
tier_of() {
    case $1 in
        .github/workflows/* | .github/actions/*) echo "3 deep the gate and the release workflows" ;;
        scripts/dev/finish.sh | scripts/dev/pr.sh | scripts/dev/review-tier.sh) echo "3 deep the review and merge scripts" ;;
        # why: the release workflow runs these with a token that writes the release; flatpak_deps.py pins what the Flatpak build downloads
        scripts/release_notes.py | scripts/release* | scripts/flatpak_deps.py) echo "3 deep the release and packaging scripts" ;;
        packaging/*) echo "3 deep the Flatpak manifest: the sandbox and its permissions" ;;
        pyproject.toml | uv.lock) echo "3 deep the dependencies and the build setup" ;;
        SECURITY.md) echo "3 deep the security policy" ;;
        # why: the reviewers write the verdict that lets a pull request auto-merge
        .claude/settings.json | .claude/hooks/* | .claude/agents/reviewer*) echo "3 deep the agent guards and reviewers" ;;
        # why: path checks (config.safe_join), the web server's host and origin guards, the folder portal, the settings file, the AI keys
        # and the Ollama install are what SECURITY.md lists as in scope
        src/podcastificator/config.py | src/podcastificator/webui.py | src/podcastificator/portal.py | src/podcastificator/settings.py) echo "3 deep a security guard (paths, web server, folder portal or settings)" ;;
        src/podcastificator/localai.py | src/podcastificator/aiprovider.py) echo "3 deep the Ollama install and the AI provider keys" ;;
        AGENTS.md | */AGENTS.md | CLAUDE.md) echo "1 light agent rules" ;;
        .claude/* | .serena/*) echo "1 light agent setup" ;;
        scripts/dev/*) echo "1 light a dev machine script" ;;
        tests/*) echo "1 light tests" ;;
        .gitignore | .gitattributes | LICENSE) echo "1 light repository files" ;;
        scripts/*) echo "1 light a dev tool" ;;
        .github/ISSUE_TEMPLATE/* | .github/*.md | docs/* | *.md) echo "0 skip documentation" ;;
        *) echo "2 standard code" ;;
    esac
}

rank=-1 tier=skip reason="nothing to review"
if printf '%s\n' "$paths" | grep -qx unreadable; then rank=2 tier=standard reason="the diff: it cannot be read, so it counts as code"; fi
for path in $(printf '%s\n' "$paths" | grep -vx unreadable || true); do
    # shellcheck disable=SC2046 # tier_of prints the rank, the tier and the reason as words
    set -- $(tier_of "$path")
    [ "$1" -gt "$rank" ] || continue
    rank=$1 tier=$2
    shift 2
    reason="$path: $*"
done

case $tier in
    skip) agent='' ;;
    standard) agent=reviewer ;;
    *) agent=reviewer-$tier ;;
esac
echo "tier=$tier"
echo "agent=$agent"
echo "reason=$reason"

if [ -n "$label" ]; then
    others=$(for t in skip light standard deep; do [ "$t" = "$tier" ] || printf 'review:%s,' "$t"; done)
    # why: the label only shows the tier in the pull request list; finish.sh recomputes it, so a missing label never blocks
    gh pr edit "$label" --remove-label "${others%,}" --add-label "review:$tier" > /dev/null 2>&1 ||
        echo "review-tier.sh: could not label #$label review:$tier (gh label create review:$tier)" >&2
fi
