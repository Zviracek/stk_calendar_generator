# Browser tests (in-calendar editor + themes)

Drive the real app in headless Chromium with real mouse/keyboard events: click-to-add, rubber-band, drawer autosave, drag to move / Alt-copy,
chip x and +, ČSJU sub-column switch, multi-select + bulk, undo/redo, delete, merged chips, and light/dark screenshots.

    pip install -r requirements-dev.txt            # embedded PostgreSQL for the test server
    cd e2e && npm install                          # puppeteer-core (+ a bundled Chromium via @sparticuz/chromium), or:
    export CHROME_PATH=/usr/bin/google-chrome      # use your own Chrome/Chromium instead
    ./run.sh editor_test.js                        # ~40 assertions, prints PASS/FAIL, exit code 1 on failure
    ./run.sh visuals.js                            # screenshots into e2e/out/

Not part of the Docker image or of `pytest` (needs Node + a browser).
