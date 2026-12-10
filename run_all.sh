#!/bin/sh
# Rebuild everything from public sources. About 2 minutes after the downloads.
set -e
cd "$(dirname "$0")/scripts"
python3 fetch.py
python3 build_datacenters.py
python3 build_batteries.py
python3 link.py
python3 figures.py
python3 make_explorer.py
