#!/bin/bash
# Link the private store's synced folders into OneDrive (macOS, Linux). See docs/HOW_TO_GENERATE.md
# ("OneDrive sync") and docs/ONEDRIVE_SYNC_PLAN.md (S6). The Windows version is link_onedrive_store.ps1.
#
#   scripts/link_onedrive_store.sh <store> <onedrive-folder>            show what would change (dry run)
#   scripts/link_onedrive_store.sh <store> <onedrive-folder> --apply    make the changes
#
# <onedrive-folder> is the CV Tailor folder inside OneDrive. It may not exist yet, but its parent must:
# a mistyped path, or OneDrive not signed in, must not silently create a local folder. It must also be
# inside OneDrive (~/Library/CloudStorage/OneDrive*, or $OneDrive); --allow-any-folder lifts that rule.
#
# For each of profiles/, outputs/ and applications/ the store gets a symbolic link to
# <onedrive-folder>/<same name>. Safe to run again: a correct link is left alone and a broken one is
# repaired. Nothing is ever deleted:
#   - an empty local folder is replaced by the link;
#   - a local folder with content is first copied into the (empty) OneDrive folder and the copy is
#     verified; only then is the original moved to <store>/.backups/onedrive-link-<time>/ and the link
#     made. If any step fails, the original stays (or is moved back) where it was;
#   - if both the local folder and the OneDrive folder have content, or a link already points at a
#     different folder with content, nothing is changed for that folder: reconcile by hand first.
# Exit codes: 0 done (or nothing to do), 1 a folder was refused or a step failed, 2 usage error.
set -uo pipefail

usage() {
    echo "Usage: $0 <store> <onedrive-folder> [--apply] [--allow-any-folder]" >&2
    exit 2
}

apply=0
any_folder=0
store=""
target=""
count=0
for arg in "$@"; do
    case "$arg" in
        --apply) apply=1 ;;
        --allow-any-folder) any_folder=1 ;;
        -h|--help) usage ;;
        -*) echo "Unknown option: $arg" >&2; usage ;;
        *)
            count=$((count + 1))
            if [ "$count" -eq 1 ]; then store="$arg"; else target="$arg"; fi
            ;;
    esac
done
[ "$count" -eq 2 ] || usage

real_dir() {
    (cd "$1" 2>/dev/null && pwd -P)
}

# --- check the arguments before anything is planned (dry run and --apply alike) -----------------

if [ ! -d "$store" ]; then
    echo "The store folder does not exist: $store" >&2
    echo "Check CVTAILOR_STORE in .env, or create the store first (cvtailor profile new <id>)." >&2
    exit 2
fi
store="$(real_dir "$store")"

target="${target%/}"
[ -n "$target" ] || usage
if [ -e "$target" ] && [ ! -d "$target" ]; then
    echo "The OneDrive folder is a file, not a folder: $target" >&2
    exit 2
fi
if [ -d "$target" ]; then
    target="$(real_dir "$target")"
else
    parent="$(dirname "$target")"
    if [ ! -d "$parent" ]; then
        echo "The folder that should contain the OneDrive folder does not exist: $parent" >&2
        echo "Check the path, and that OneDrive is running and signed in. Nothing was changed." >&2
        exit 2
    fi
    target="$(real_dir "$parent")/$(basename "$target")"
fi

case "$target/" in
    "$store"/*) echo "The OneDrive folder must be outside the store." >&2; exit 2 ;;
esac

inside_onedrive() {
    local root
    for root in "$HOME"/Library/CloudStorage/OneDrive* "${OneDrive:-}"; do
        [ -n "$root" ] && [ -d "$root" ] || continue
        root="$(real_dir "$root")"
        case "$target/" in "$root"/*) return 0 ;; esac
    done
    return 1
}
if [ "$any_folder" -eq 0 ] && ! inside_onedrive; then
    echo "The folder is not inside OneDrive: $target" >&2
    echo "Expected a folder under ~/Library/CloudStorage/OneDrive-... (macOS). Check the path, or pass" >&2
    echo "--allow-any-folder if you really mean this folder. Nothing was changed." >&2
    exit 2
fi

# --- plan and, with --apply, do ---------------------------------------------------------------------

stamp="$(date +%Y%m%d-%H%M%S)"
backup_root="$store/.backups/onedrive-link-$stamp"
problems=0
changes=0
# Set while a store folder sits in the backup without its link yet; the trap moves it back.
restore_from=""
restore_to=""

restore() {
    if [ -n "$restore_from" ] && [ -d "$restore_from" ] && [ ! -e "$restore_to" ] && [ ! -L "$restore_to" ]; then
        mv "$restore_from" "$restore_to" && echo "  Restored the local folder to $restore_to."
    fi
    restore_from=""
    restore_to=""
}
trap 'restore' EXIT
trap 'restore; exit 1' INT TERM

if [ "$apply" -eq 1 ]; then
    echo "Applying changes."
else
    echo "Dry run: nothing is changed. Add --apply to make these changes."
fi

say() { echo "  $*"; }

fail() {
    say "FAILED: $*"
    problems=$((problems + 1))
}

run() {
    # Print a planned step; perform it only with --apply. Returns the step's status.
    say "-> $*"
    changes=$((changes + 1))
    [ "$apply" -eq 1 ] || return 0
    "$@"
}

is_empty_dir() {
    [ -d "$1" ] && [ -z "$(ls -A "$1")" ]
}

same_tree() {
    # Whether two folders hold the same files with the same content.
    if command -v diff >/dev/null 2>&1; then
        diff -r "$1" "$2" >/dev/null 2>&1
    else
        [ "$(cd "$1" && find . | LC_ALL=C sort)" = "$(cd "$2" && find . | LC_ALL=C sort)" ]
    fi
}

ensure_dir() {
    [ -d "$1" ] || run mkdir -p "$1"
}

make_link() {
    # $1 = link in the store, $2 = folder in OneDrive
    ensure_dir "$2" || { fail "could not create $2"; return 1; }
    run ln -s "$2" "$1" || { fail "could not create the link $1"; return 1; }
}

move_content() {
    # A local folder with content and an empty or missing OneDrive folder: copy, verify, move, link.
    local link="$1" want="$2" name="$3"
    ensure_dir "$want" || { fail "could not create $want"; return 1; }
    if ! run cp -Rp "$link/." "$want/"; then
        fail "copying into OneDrive did not finish. The local folder is unchanged; remove the partial copy from $want before running again."
        return 1
    fi
    if [ "$apply" -eq 1 ] && ! same_tree "$link" "$want"; then
        fail "the copy in OneDrive differs from the local folder. The local folder is unchanged; check $want."
        return 1
    fi
    say "   (the copy is compared with the original before anything is moved)"
    ensure_dir "$backup_root" || { fail "could not create $backup_root"; return 1; }
    if ! run mv "$link" "$backup_root/$name"; then
        fail "could not move the local folder to the backup. It is unchanged; the copy in OneDrive stays."
        return 1
    fi
    if [ "$apply" -eq 1 ]; then
        restore_from="$backup_root/$name"
        restore_to="$link"
    fi
    if ! run ln -s "$want" "$link"; then
        restore
        fail "could not create the link. The local folder was moved back."
        return 1
    fi
    restore_from=""
    restore_to=""
}

ensure_dir "$target" || { fail "could not create $target"; exit 1; }

for name in profiles outputs applications; do
    link="$store/$name"
    want="$target/$name"
    echo "$name/:"

    if [ -e "$want" ] && [ ! -d "$want" ]; then
        say "REFUSED: a file is in the way in OneDrive ($want). Move it and run again."
        problems=$((problems + 1))
        continue
    fi

    if [ -L "$link" ]; then
        current="$(readlink "$link")"
        if [ -d "$want" ] && [ "$(real_dir "$link")" = "$(real_dir "$want")" ]; then
            say "already linked to the OneDrive folder."
            continue
        fi
        if [ ! -e "$link" ] || is_empty_dir "$link"; then
            say "a link to a missing or empty folder ($current); repairing it."
            ensure_dir "$want" || { fail "could not create $want"; continue; }
            run rm "$link" || { fail "could not remove the old link"; continue; }  # the link only
            run ln -s "$want" "$link" || fail "could not create the link $link"
            continue
        fi
        say "REFUSED: links to another folder with content ($current)."
        say "Move that content into $want (or run this script with that folder's parent), then run again."
        problems=$((problems + 1))
        continue
    fi

    if [ -e "$link" ] && [ ! -d "$link" ]; then
        say "REFUSED: a file is in the way. Move it out of the store and run again."
        problems=$((problems + 1))
        continue
    fi

    if [ -d "$link" ]; then
        if is_empty_dir "$link"; then
            say "an empty local folder; replacing it with a link."
            run rmdir "$link" || { fail "could not remove the empty folder"; continue; }
            make_link "$link" "$want"
            continue
        fi
        if [ -d "$want" ] && ! is_empty_dir "$want"; then
            say "REFUSED: the local folder and the OneDrive folder both have content."
            say "Reconcile them by hand (keep one copy of each file), empty one of them, and run again."
            problems=$((problems + 1))
            continue
        fi
        say "a local folder with content; copying it into OneDrive, backing it up and linking."
        move_content "$link" "$want" "$name"
        continue
    fi

    say "missing; creating the link."
    make_link "$link" "$want"
done

echo
if [ "$problems" -gt 0 ]; then
    echo "$problems folder(s) refused or failed; see above. Their store folders were left as they were."
    exit 1
fi
if [ "$changes" -eq 0 ]; then
    echo "Nothing to do: the store is already linked."
elif [ "$apply" -eq 1 ]; then
    echo "Done. Check the result with: cvtailor store doctor"
else
    echo "Run again with --apply to make these changes."
fi
exit 0
