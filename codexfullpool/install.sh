#!/usr/bin/env bash
# The first version was installed with this file and its updater still points here. The installer is ../install.sh now.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../install.sh" codex
