#!/bin/bash
# Link the private store's synced folders into OneDrive (macOS, Linux). See docs/HOW_TO_GENERATE.md
# ("OneDrive sync") and docs/ONEDRIVE_SYNC_PLAN.md (S6). The Windows version is link_onedrive_store.ps1.
#
#   scripts/link_onedrive_store.sh <store> <onedrive-folder>            show what would change (dry run)
#   scripts/link_onedrive_store.sh <store> <onedrive-folder> --apply    make the changes
#
# For each of profiles/, outputs/ and applications/ the store gets a symbolic link to
# <onedrive-folder>/<same name>. Safe to run again: a correct link is left alone and a broken one is
# repaired. Nothing is ever deleted:
#   - an empty local folder is replaced by the link;
#   - a local folder with content is moved to <store>/.backups/onedrive-link-<time>/ and its content is
#     copied into the (empty) OneDrive folder, so the app keeps seeing it;
#   - if both the local folder and the OneDrive folder have content, or a link already points at a
#     different folder with content, nothing is changed for that folder: reconcile by hand first.
# Exit codes: 0 done (or nothing to do), 1 at least one folder was refused, 2 usage error.
set -euo pipefail

usage() {
    echo "Usage: $0 <store> <onedrive-folder> [--apply]" >&2
    exit 2
}

apply=0
positional=()
for arg in "$@"; do
    case "$arg" in
        --apply) apply=1 ;;
        -h|--help) usage ;;
        -*) echo "Unknown option: $arg" >&2; usage ;;
        *) positional+=("$arg") ;;
    esac
done
[ "${#positional[@]}" -eq 2 ] || usage
store="${positional[0]%/}"
target="${positional[1]%/}"

if [ ! -d "$store" ]; then
    echo "The store folder does not exist: $store" >&2
    echo "Check CVTAILOR_STORE in .env, or create the store first (cvtailor profile new <id>)." >&2
    exit 2
fi
store="$(cd "$store" && pwd -P)"
case "$target" in
    /*) ;;
    *) target="$(pwd -P)/$target" ;;
esac
case "$target/" in
    "$store"/*) echo "The OneDrive folder must be outside the store." >&2; exit 2 ;;
esac

stamp="$(date +%Y%m%d-%H%M%S)"
backup_root="$store/.backups/onedrive-link-$stamp"
refused=0
changes=0

if [ "$apply" -eq 1 ]; then
    echo "Applying changes."
else
    echo "Dry run: nothing is changed. Add --apply to make these changes."
fi

say() { echo "  $*"; }

run() {
    # Print a planned step; perform it only with --apply.
    say "-> $*"
    changes=$((changes + 1))
    if [ "$apply" -eq 1 ]; then
        "$@"
    fi
}

is_empty_dir() {
    [ -d "$1" ] && [ -z "$(ls -A "$1")" ]
}

real_dir() {
    (cd "$1" 2>/dev/null && pwd -P)
}

if [ ! -d "$target" ]; then
    run mkdir -p "$target"
fi

for name in profiles outputs applications; do
    link="$store/$name"
    want="$target/$name"
    echo "$name/:"

    if [ -L "$link" ]; then
        current="$(readlink "$link")"
        if [ -d "$want" ] && [ "$(real_dir "$link")" = "$(real_dir "$want")" ]; then
            say "already linked to the OneDrive folder."
            continue
        fi
        if [ ! -e "$link" ] || is_empty_dir "$link"; then
            say "a link to a missing or empty folder ($current); repairing it."
            [ -d "$want" ] || run mkdir -p "$want"
            run rm "$link"            # removes the link only, never what it points at
            run ln -s "$want" "$link"
            continue
        fi
        say "REFUSED: links to another folder with content ($current)."
        say "Move that content into $want (or run this script with that folder's parent), then run again."
        refused=$((refused + 1))
        continue
    fi

    if [ -e "$link" ] && [ ! -d "$link" ]; then
        say "REFUSED: a file is in the way. Move it out of the store and run again."
        refused=$((refused + 1))
        continue
    fi

    if [ -d "$link" ]; then
        if is_empty_dir "$link"; then
            say "an empty local folder; replacing it with a link."
            [ -d "$want" ] || run mkdir -p "$want"
            run rmdir "$link"
            run ln -s "$want" "$link"
            continue
        fi
        if [ -d "$want" ] && ! is_empty_dir "$want"; then
            say "REFUSED: the local folder and the OneDrive folder both have content."
            say "Reconcile them by hand (keep one copy of each file), empty one of them, and run again."
            refused=$((refused + 1))
            continue
        fi
        say "a local folder with content; backing it up, copying it into OneDrive and linking."
        [ -d "$backup_root" ] || run mkdir -p "$backup_root"
        run mv "$link" "$backup_root/$name"
        [ -d "$want" ] || run mkdir -p "$want"
        run cp -Rp "$backup_root/$name/." "$want/"
        run ln -s "$want" "$link"
        continue
    fi

    say "missing; creating the link."
    [ -d "$want" ] || run mkdir -p "$want"
    run ln -s "$want" "$link"
done

echo
if [ "$refused" -gt 0 ]; then
    echo "$refused folder(s) refused; see above. Nothing was changed for them."
elif [ "$changes" -eq 0 ]; then
    echo "Nothing to do: the store is already linked."
elif [ "$apply" -eq 1 ]; then
    echo "Done. Check the result with: cvtailor store doctor"
else
    echo "Run again with --apply to make these changes."
fi
[ "$refused" -eq 0 ]
