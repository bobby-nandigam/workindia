#!/bin/zsh
cd -- "${0:A:h}" || exit 1
python3 -m recruitment.ui --open
status=$?
if (( status != 0 )); then
  read -r '?Press Return to close this window. '
fi
exit $status
