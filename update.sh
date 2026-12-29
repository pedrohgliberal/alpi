#!/bin/bash

# ALPI update: puts this clone on the latest release (the newest v* tag), the tested snapshot
# real machines should run. './update.sh main' follows the development line instead (main, with
# its latest commits), and './update.sh check' only says whether there is something newer (the
# full-update command runs it). Run it before ./bootstrap.sh on a new machine and before each playbook
# run. The settings in host_vars/ are git-ignored, so switching never touches them.

set -e

C_RESET='\033[0m'
C_BLUE='\033[1;34m'
C_GREEN='\033[1;32m'
C_YELLOW='\033[1;33m'
C_RED='\033[1;31m'

# %s, not echo -e: commit subjects and paths are printed as they are
prompt() { printf '%b %s\n' "${C_BLUE}==>${C_RESET}" "$1"; }
success() { printf '%b %s\n' "${C_GREEN}SUCCESS:${C_RESET}" "$1"; }
warn() { printf '%b %s\n' "${C_YELLOW}WARNING:${C_RESET}" "$1"; }
error() { printf '%b %s\n' "${C_RED}ERROR:${C_RESET}" "$1"; }
detail() { printf '      %s\n' "$1"; }

MAX_COMMITS=20  # listed per update; the rest is only counted

# "release v1.2.0 (abc1234)" or "main (abc1234), not a release": where the clone is
position() {
    local tag branch hash
    hash=$(git rev-parse --short HEAD)
    tag=$(git tag --points-at HEAD --list 'v*' --sort=-v:refname | head -n 1)
    branch=$(git branch --show-current)
    if [ -n "$tag" ]; then
        echo "release $tag ($hash)${branch:+, on branch $branch}"
    else
        echo "${branch:-a detached commit} ($hash), not a release"
    fi
}

# What changed between commit $1 and the current one
report_changes() {
    local old=$1 count
    if [ "$old" = "$(git rev-parse HEAD)" ]; then
        prompt "Already up to date: ALPI's files did not change."
    elif git merge-base --is-ancestor "$old" HEAD; then
        count=$(git rev-list --count "$old..HEAD")
        prompt "New commits in this update: $count (newest first)"
        git --no-pager log -n "$MAX_COMMITS" --format='      %h %s' "$old..HEAD"
        if [ "$count" -gt "$MAX_COMMITS" ]; then
            detail "... and $((count - MAX_COMMITS)) more: git log ${old:0:7}..HEAD"
        fi
    elif git merge-base --is-ancestor HEAD "$old"; then
        count=$(git rev-list --count "HEAD..$old")
        warn "This went back to an older version: $count commit(s) you had are not in it."
        detail "What the playbook already changed on this machine is not undone."
    else
        prompt "Switched to a different line of history (from ${old:0:7})."
    fi
}

next_steps() {
    local vault=""
    if grep -qs "\$ANSIBLE_VAULT" group_vars/all/secrets.yml; then vault=" --ask-vault-pass"; fi
    echo
    prompt "Only ALPI's own files were updated; nothing was installed or changed on the system."
    if [ -f host_vars/127.0.0.1/bootstrap.yml ]; then
        detail "Your settings in host_vars/ were kept. Next:"
        detail "ansible-playbook site.yml -K --tags resolve$vault   # preview, changes nothing"
        detail "ansible-playbook site.yml -K$vault                  # apply it to this machine"
    else
        detail "This machine is not set up yet. Next:"
        detail "./bootstrap.sh   # installs Ansible, asks the settings, opens the package picker"
    fi
}

# git with its output kept for git_reason. Not with --quiet, which also hides some reasons: a fetch
# that refuses to replace a tag then fails without a word. In English, as this script, whatever the
# system's language: the reason is also searched below.
run_git() {
    git_status=0
    git_output=$(LC_ALL=C git "$@" 2>&1) || git_status=$?
    return "$git_status"
}

# Why the last run_git failed, in git's words
git_reason() {
    local line
    if [ -z "$git_output" ]; then
        detail "git gave no reason (exit status $git_status)."
        return
    fi
    detail "git says:"
    while IFS= read -r line; do detail "  $line"; done <<< "$git_output"
}

# './update.sh check': is there something newer for this clone? On main, main's latest commit,
# otherwise the newest release. Only asks the repository: nothing is fetched or changed, and a
# failure is a warning, since full-update goes on after it.
check_for_updates() {
    local newest hash what cmd
    if ! GIT_TERMINAL_PROMPT=0 run_git ls-remote --refs origin refs/heads/main 'refs/tags/v*'; then
        warn "Could not check for a newer ALPI."
        git_reason
        return
    fi
    if [ "$(git branch --show-current)" = main ]; then
        hash=$(awk '$2 == "refs/heads/main" {print $1}' <<< "$git_output")
        what="new commits on main" cmd="./update.sh main"
    else
        newest=$(sed -n 's|.*refs/tags/||p' <<< "$git_output" | sort -V | tail -n 1)
        hash=$(awk -v ref="refs/tags/$newest" '$2 == ref {print $1}' <<< "$git_output")
        what="release $newest" cmd="./update.sh"
    fi
    # A commit this clone does not have yet is not an ancestor either
    if [ -z "$hash" ] || git merge-base --is-ancestor "$hash" HEAD 2>/dev/null; then
        prompt "ALPI is up to date: $(position)."
    else
        warn "ALPI has something newer: $what. This clone is at: $(position)."
        detail "To get it: cd $PWD && $cmd, then run the playbook."
    fi
    detail "Programs ALPI takes from their vendors' releases are updated by the playbook, which full-update runs."
}

switch_failed() {
    error "Could not switch to $1."
    git_reason
    detail "The clone is now at: $(position)"
    detail "If files changed here are in the way, set them aside with 'git stash', run"
    detail "this script again, and bring them back with 'git stash pop'."
    exit 1
}

if [ ! -f "site.yml" ] || [ ! -d "group_vars/all" ]; then
    error "Run this script from the root of the alpi project."
    exit 1
fi

case "${1:-release}" in
    release|main) ;;
    check) check_for_updates; exit 0 ;;
    *) error "Usage: ./update.sh [main|check]"; exit 1 ;;
esac

old=$(git rev-parse HEAD)
prompt "This clone is at: $(position)"

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    warn "ALPI files changed in this clone (git keeps the changes, or stops if they clash):"
    git --no-pager diff --name-only HEAD | sed 's/^/      /'
fi

prompt "Looking for new releases and commits in $(git remote get-url origin)..."
fetched=true
run_git fetch --tags origin || fetched=false
if [[ $git_output == *"would clobber existing tag"* ]]; then
    warn "These tags differ from the repository's; the ones in this clone were kept:"
    sed -n 's/^ ! \[rejected\] *\([^ ]*\) .*would clobber existing tag.*/      \1/p' <<< "$git_output"
    detail "To take the repository's, run 'git fetch --tags --force origin', then this script again."
    # Refusing one tag, git saves nothing, not even what it lists as updated. Without --tags it
    # brings main and the new tags on it, and leaves the existing ones alone.
    fetched=true
    run_git fetch origin || fetched=false
fi
if [ "$fetched" = false ]; then
    error "Could not download from the repository."
    git_reason
    detail "Nothing changed: the clone is still at $(position)."
    exit 1
fi

if [ "${1:-release}" = main ]; then
    prompt "Switching to main, the development line, and getting its latest commits..."
    run_git checkout main || switch_failed "main"
    run_git pull --ff-only || switch_failed "the latest commit of main"
    report_changes "$old"
    success "On main ($(git log -1 --format='%h %s'))."
    detail "Its latest commits may not be in a release yet. './update.sh' goes back to the"
    detail "newest release."
    next_steps
    exit 0
fi

latest=$(git tag --list 'v*' --sort=-v:refname | head -n 1)
if [ -z "$latest" ]; then
    error "No release yet. Use './update.sh main'."
    exit 1
fi
prompt "The newest release is $latest, from $(git log -1 --format=%cs "$latest"). Switching to it..."
run_git -c advice.detachedHead=false checkout "$latest" || switch_failed "release $latest"
report_changes "$old"
success "On release $latest."
detail "Releases are the tested versions. './update.sh main' follows the latest commits instead."
next_steps
