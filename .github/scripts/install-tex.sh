#!/usr/bin/env bash
# Install the TeX each CI job needs and put it on PATH. Called by tests.yml and web.yml.
#
# Third-party setup actions (teatimeguest/setup-texlive-action and the like) are blocked for this
# repository ("Repository access blocked" at "Set up job"), so TeX comes from plain shell:
#   Linux    a TeX Live tree under ~/texlive, installed by install-tl. The workflows cache that folder
#            (actions/cache, keyed on this file), so a run on a warm cache only adds it to PATH.
#            If install-tl fails, apt installs the Debian packages instead (slower, but it needs no
#            mirror to agree with us).
#   macOS    BasicTeX from Homebrew, then the packages templates/cv/main.tex.jinja2 loads.
#   Windows  MiKTeX from Chocolatey; the same packages one at a time, the rest fetched while compiling.
# Changing this file changes the Linux cache key, so edit the package lists here, not in the workflows.
set -euo pipefail

texdir="$HOME/texlive"

find_bin() { ls -d "$texdir"/bin/*/ 2>/dev/null | head -n 1 | sed 's:/$::' || true; }

tex_ready() {
  local bin
  bin="$(find_bin)"
  [ -n "$bin" ] && PATH="$bin:$PATH" pdflatex --version >/dev/null 2>&1 && PATH="$bin:$PATH" kpsewhich carlito.sty >/dev/null 2>&1
}

# Runs as its own process (see below), so that `set -e` stops it at the first failure.
linux_install_tl() {
  local work attempt bin
  work="$(mktemp -d)"
  cd "$work"
  for attempt in 1 2 3; do
    if curl -fsSL --retry 3 -o install-tl.tar.gz https://mirror.ctan.org/systems/texlive/tlnet/install-tl-unx.tar.gz; then
      break
    fi
    [ "$attempt" = 3 ] && return 1
    sleep 5
  done
  tar -xzf install-tl.tar.gz
  cat > texlive.profile <<PROFILE
selected_scheme scheme-infraonly
TEXDIR $texdir
TEXMFLOCAL $texdir/texmf-local
TEXMFSYSCONFIG $texdir/texmf-config
TEXMFSYSVAR $texdir/texmf-var
instopt_adjustpath 0
tlpdbopt_autobackup 0
tlpdbopt_install_docfiles 0
tlpdbopt_install_srcfiles 0
PROFILE
  perl install-tl-*/install-tl --profile=texlive.profile --repository=https://mirror.ctan.org/systems/texlive/tlnet
  bin="$(find_bin)"
  # Only the packages the CV and cover-letter renders open: traced with `pdflatex -recorder` over the
  # requires_latex tests (2026-11-30). Whole collections (latexextra, fontsextra) are gigabytes and took
  # over 12 minutes on a cold cache. If a template gains a \usepackage, add its package here.
  "$bin/tlmgr" install latex latex-bin latex-fonts pdftex babel babel-english amsfonts cm ec fontname \
    carlito fontaxes figureversions mweights lato microtype geometry xcolor enumitem needspace \
    hyperref refcount etoolbox xkeyval graphics graphics-cfg graphics-def iftex kvoptions \
    kvsetkeys kvdefinekeys ltxcmds l3backend url pdftexcmds infwarerr intcalc bigintcalc bitset \
    gettitlestring hycolor pdfescape stringenc uniquecounter rerunfilecheck auxhook atbegshi \
    atveryend letltxmacro tools mptopdf
}

if [ "${1:-}" = "--linux-install-tl" ]; then
  linux_install_tl
  exit 0
fi

case "${RUNNER_OS:-$(uname -s)}" in
  Linux)
    if tex_ready; then
      echo "TeX Live restored from cache"
    else
      rm -rf "$texdir"
      if bash "$0" --linux-install-tl && tex_ready; then
        echo "TeX Live installed with install-tl"
      else
        echo "install-tl failed; falling back to apt"
        rm -rf "$texdir"
        sudo apt-get -o DPkg::Lock::Timeout=600 update
        sudo apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends \
          texlive-latex-base texlive-latex-recommended texlive-latex-extra texlive-fonts-extra
      fi
    fi
    bin="$(find_bin)"
    if [ -n "$bin" ] && [ -x "$bin/pdflatex" ]; then
      echo "$bin" >> "${GITHUB_PATH:-/dev/null}"
    fi
    ;;
  macOS|Darwin)
    brew install --cask basictex
    echo "/Library/TeX/texbin" >> "${GITHUB_PATH:-/dev/null}"
    export PATH="/Library/TeX/texbin:$PATH"
    sudo tlmgr update --self
    sudo tlmgr install carlito fontaxes mweights lato microtype geometry xcolor enumitem \
      needspace hyperref refcount amsfonts
    ;;
  Windows|MINGW*|MSYS*)
    choco install miktex --no-progress -y
    bin="/c/Program Files/MiKTeX/miktex/bin/x64"
    echo "C:\\Program Files\\MiKTeX\\miktex\\bin\\x64" >> "${GITHUB_PATH:-/dev/null}"
    export PATH="$bin:$PATH"
    # Packages a document asks for are fetched while it compiles; the rest up front.
    initexmf --admin --set-config-value='[MPM]AutoInstall=1'
    miktex --admin packages update-package-database
    miktex --admin packages update
    # "packages install" fails on a package the basic set already has, so one at a time.
    for package in carlito fontaxes mweights lato microtype geometry xcolor enumitem \
        needspace hyperref refcount amsfonts; do
      miktex --admin packages install "$package" || echo "$package: already installed"
    done
    initexmf --admin --update-fndb
    ;;
  *)
    echo "No TeX installer for ${RUNNER_OS:-unknown}" >&2
    exit 1
    ;;
esac
