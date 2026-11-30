#!/bin/bash
# Install macOS quick-access launchers for this checkout. Safe to run again: it replaces what it
# wrote before. Run it again after moving the checkout. See docs/SHORTCUTS.md.
#
#   - Desktop "CV Tailor.command" and "Stop CV Tailor.command" (double-click)
#   - zsh aliases cvstart, cvstop, cvstatus, cvrestart and cvopen in ~/.zshrc, inside a block marked
#     "# >>> cv-tailor >>>" ... "# <<< cv-tailor <<<" that is replaced on every run
#
#   scripts/install_mac_shortcuts.sh              install or refresh
#   scripts/install_mac_shortcuts.sh --dry-run    show what would change; write nothing
#   scripts/install_mac_shortcuts.sh --uninstall  remove the Desktop files and the ~/.zshrc block
#
# The project root is derived from this file's location. HOME decides where files go, so the
# script can be tried against a throwaway HOME.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
LAUNCHER="$PROJECT_ROOT/scripts/mac_gui.sh"
DESKTOP="$HOME/Desktop"
ZSHRC="$HOME/.zshrc"
BEGIN="# >>> cv-tailor >>>"
END="# <<< cv-tailor <<<"
# Lines an earlier installer wrote outside a marked block (including the removed legacy-UI alias).
OLD_ALIAS_PATTERN='^alias cv(start|stop|status|restart|legacy|open)=.*mac_gui\.sh'

dry_run=0
uninstall=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) dry_run=1 ;;
        --uninstall) uninstall=1 ;;
        -h|--help) sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Usage: $0 [--dry-run] [--uninstall]" >&2; exit 2 ;;
    esac
done

say() {
    if [ "$dry_run" -eq 1 ]; then echo "[dry run] $*"; else echo "$*"; fi
}

# Run a command unless this is a dry run.
do_it() {
    if [ "$dry_run" -eq 0 ]; then "$@"; fi
}

# Print ~/.zshrc without the marked block and without old unmarked cv alias lines.
zshrc_without_block() {
    [ -f "$ZSHRC" ] || return 0
    # Also drop the block an earlier local installer wrote under "cv-tailor shortcuts" markers.
    awk -v b="$BEGIN" -v e="$END" -v pat="$OLD_ALIAS_PATTERN" '
        $0 == b || $0 == "# >>> cv-tailor shortcuts >>>" { skip = 1; next }
        $0 == e || $0 == "# <<< cv-tailor shortcuts <<<" { skip = 0; next }
        skip { next }
        $0 ~ pat { next }
        { print }
    ' "$ZSHRC"
}

write_command_file() {
    local file="$1" args="$2"
    say "Writing $file"
    if [ "$dry_run" -eq 0 ]; then
        printf '#!/bin/bash\nexec "%s" %s\n' "$LAUNCHER" "$args" >"$file"
        chmod +x "$file"
    fi
}

remove_if_present() {
    local file="$1"
    if [ -e "$file" ]; then
        say "Removing $file"
        do_it rm -f "$file"
    fi
}

replace_zshrc() {
    # $1: a file holding the new content of ~/.zshrc
    if [ "$dry_run" -eq 0 ]; then
        cat "$1" >"$ZSHRC"
    fi
}

tmp="$(mktemp)"
trap 'rm -f "$tmp" "$tmp.trim" "$tmp.new"' EXIT

if [ "$uninstall" -eq 1 ]; then
    remove_if_present "$DESKTOP/CV Tailor.command"
    remove_if_present "$DESKTOP/Stop CV Tailor.command"
    remove_if_present "$DESKTOP/CV Tailor (legacy UI).command"
    if [ -f "$ZSHRC" ] && { grep -qF "$BEGIN" "$ZSHRC" || grep -Eq "$OLD_ALIAS_PATTERN" "$ZSHRC"; }; then
        say "Removing the cv-tailor aliases from $ZSHRC"
        zshrc_without_block >"$tmp"
        replace_zshrc "$tmp"
    else
        say "No cv-tailor aliases found in $ZSHRC"
    fi
    say "Uninstalled. Open a new terminal to drop cvstart and the other aliases."
    exit 0
fi

[ -f "$LAUNCHER" ] || { echo "Launcher not found: $LAUNCHER" >&2; exit 1; }
do_it chmod +x "$LAUNCHER"
do_it mkdir -p "$DESKTOP"

write_command_file "$DESKTOP/CV Tailor.command" "start"
write_command_file "$DESKTOP/Stop CV Tailor.command" "stop"
remove_if_present "$DESKTOP/CV Tailor (legacy UI).command"

# Replace any previous block (and old unmarked alias lines) so the aliases follow this checkout.
zshrc_without_block >"$tmp"
# Drop trailing blank lines so repeated runs do not grow the file.
awk '/^[[:space:]]*$/ { blank++; next } { for (i = 0; i < blank; i++) print ""; blank = 0; print }' "$tmp" >"$tmp.trim"
mv "$tmp.trim" "$tmp"
{
    cat "$tmp"
    [ -s "$tmp" ] && echo
    echo "$BEGIN"
    printf "alias cvstart='\"%s\" start'\n" "$LAUNCHER"
    printf "alias cvstop='\"%s\" stop'\n" "$LAUNCHER"
    printf "alias cvstatus='\"%s\" status'\n" "$LAUNCHER"
    printf "alias cvrestart='\"%s\" restart'\n" "$LAUNCHER"
    printf "alias cvopen='\"%s\" open'\n" "$LAUNCHER"
    echo "$END"
} >"$tmp.new"
say "Writing the cv-tailor alias block to $ZSHRC"
replace_zshrc "$tmp.new"
rm -f "$tmp.new"
say "Added aliases cvstart, cvstop, cvstatus, cvrestart, cvopen. Open a new terminal, or run: source ~/.zshrc"
