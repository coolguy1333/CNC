# Shop Toolkit

A web app for an FRC team shop: CNC router feeds & speeds (set up for the **OMIO X8** by default, or any router), a spoilboard surfacing planner,
the usual shop calculators (drill/tap, weights, cut lists, bending, converters), FRC engineering calculators
(drivetrain, elevator, arm, flywheel, belts & chain, wiring, pneumatics, weight budget), and the shop's shared
records (tool library, tested settings, job log, inventory, maintenance) with written guides.

Python standard library only (HTTP server + SQLite). No login by default (an optional editing password is one setting
away), no build step, no external services.

## What's in it

| Area | Pages |
| --- | --- |
| **CNC Router** | **Feeds & Speeds** (pick the material and endmill, get rpm, feed, depth, stepover, plunge/ramp), **Check My Settings** (type in what CAM has, get a "looks good / fix this" verdict), Spoilboard Surfacing (lines, time, sketch), Hole & Tool Size (round-hole toolpath, measure what an undersized tool really cuts, fits and FRC bearings) |
| **Shop Calculators** | Drill, Tap & Hardware (tap drill, clearance, socket-head counterbore, thread-forming holes, pop-rivet holes), Cut List optimiser, Part Weight, Sheet Bending, Mill, Drill, Lathe & Saw speeds and bandsaw blade choice, Converter & Fractions (with nearest drill) |
| **FRC Engineering** | Drivetrain, Elevator, Arm, Flywheel, Belts & Chain, Wiring & Power, Pneumatics, Weight Budget |
| **Our Shop** | Tool Library, Tested Settings, Materials, Job Log, Inventory (low-stock flags), Maintenance (overdue flags), Settings & Backups (machine limits, machine pack, FRC switch, snapshots, restore, export/import, sign-in) |
| **Guides** | Shop Safety, Running the OMIO X8 (checklists; OMIO X8 machine pack only), CAM Checklist (Fusion 360), Troubleshooting, Materials & Terms, Links |

### Kept simple on purpose

- Each calculator asks only for what matters (for Feeds & Speeds: the material and the endmill). Everything else has a
  sensible default and sits under **More options**, which opens by itself if you changed something in it.
- Results lead with the two or three numbers you type into CAM. Warnings are always shown; the longer advice is folded
  under "more tips".
- The sidebar is five folders with one open at a time; a closed folder still shows a badge if something inside needs
  attention (an overdue maintenance task, a low-stock item).
- Record tables (tools, tested settings, job log, inventory, maintenance) show one **Edit** button per row. Copy and
  delete are inside the edit dialog.

Materials live in a **Materials** table, seeded with what the shop cuts: **aluminum (6061), polycarbonate, and the MDF
spoilboard** (surfaced with the facemill), with numbers calibrated to the team's tested cuts. You can add others (with their
surface speed, chipload, depth per pass and cutting force) on the Materials page; a material that tested settings or the
job log still use can't be deleted, and a material's key never changes, so existing records keep working.

### Machine pack and FRC pages

The **machine pack** (Settings & Backups, or `MACHINE_PACK` for a new install) holds what is specific to one machine:

| Pack | What it adds |
| --- | --- |
| `omio-x8` (default) | The team's OMIO X8 starter tools and tested settings, maintenance tasks that name the OMIO manual, "OMIO X8" as the default machine, the Running the OMIO X8 guide and links, and the community spindle-speed advice |
| `none` | Nothing machine-specific: no starter tools or tested settings, generic maintenance tasks, no default machine name |

Machine limits (rpm, feed, power, travel) are ordinary settings either way. Switching packs never deletes data; after
switching to `omio-x8`, **Restore built-in tools** on the Tool Library page adds its tools and tested settings.

The **FRC Engineering** pages are on by default; untick *Show the FRC Engineering pages* in Settings to hide them.

### How the feeds & speeds work

The model is calibrated to the team's own tested cuts, and those win whenever they exist:

| Cut | Tested |
| --- | --- |
| 5 mm Thrifty Bot (cuts 4.6 mm), aluminum slot | 24,000 rpm, 68 in/min (1,727 mm/min), 1/16 in per pass |
| same tool, polycarbonate slot | 24,000 rpm, 155 in/min (3,937 mm/min), 1/8 in per pass |
| 2.5 in facemill, MDF spoilboard | 5,000 rpm, 30 in/min (762 mm/min), 0.0015 in/tooth, 4 flutes |

For a tool and material with no tested setting, the calculator scales from those numbers (chipload and depth in
proportion to diameter, surface speed from the material, chip thinning for narrow cuts, less chipload per tooth on
multi-flute tools because chip room is shared) and checks spindle load and tool deflection. Other operations (pocket,
side cut, adaptive, finish) scale from the tested slot. Passes are counted like CAM counts them (stock thickness
divided by the depth per pass); the optional extra depth into the spoilboard rides along on the last pass.
"Save as tested" turns any run that worked into the shop's recommendation. **Check My Settings** runs the same model
backwards: give it the rpm and feed that CAM has and it reports the chipload against what we'd use, the spindle load and
the tool deflection. `tests/calc.test.js` pins the calibration and `tests/fuzz.test.js` throws random and extreme inputs
at every calculator.

Everything is a starting point. Run a scrap test first.

## Run it

```bash
DATA_DIR=./data python3 server.py        # http://localhost:8080
python3 -m unittest discover tests       # server, calculator maths and (if Playwright is installed) browser tests
node --test tests/calc.test.js tests/fuzz.test.js   # just the calculators, including the random-input fuzzing
```

## Deploy with WebManager

Add this repo as a source and deploy it **as an app**. Nothing needs configuring. Data lives in the app's `/data`
volume (`cnc.sqlite3`, plus a `backups/` folder). **Set `ALLOWED_HOSTS`** to the address people use (the server logs a
warning at start while it is empty).

## Settings (environment variables)

All optional; leaving them unset keeps the behavior of earlier versions.

| Variable | Default | What it does |
| --- | --- | --- |
| `ALLOWED_HOSTS` | empty (any host) | Comma-separated host names; requests for any other `Host` are refused, which blocks DNS-rebinding tricks. A warning is logged at start while it is empty. |
| `SHOP_WRITE_PASSWORD` | empty (open) | When set, reading stays open but every change needs a sign-in with this password (Settings & Backups). The sign-in lasts 30 days per device (the server checks the age too, not just the browser); changing the password signs everyone out. |
| `MACHINE_PACK` | `omio-x8` | Starter data for a new install: `omio-x8` or `none` (see above). Changeable later in Settings. |
| `TRUST_PROXY` | on | Whether the per-IP write and password limits believe `X-Real-IP` from a proxy listed in `TRUSTED_PROXIES` (any other peer is never believed). The proxy must **overwrite** the header with the visitor's address (nginx: `proxy_set_header X-Real-IP $remote_addr;`); if yours passes a client's own `X-Real-IP` through, set `TRUST_PROXY=0` or everyone could dodge the limits. WebManager sets this itself, and its nginx overwrites the header. |
| `TRUSTED_PROXIES` | loopback + private ranges | Comma-separated addresses/CIDRs whose `X-Real-IP` is believed, e.g. `127.0.0.1,172.17.0.1`. The default (127/8, ::1, 10/8, 172.16/12, 192.168/16, 100.64/10, fc00::/7, fe80::/10) fits WebManager, where the proxy reaches the container from the bridge gateway. Narrow it to your proxy's address if other machines on your network can reach the app directly. |
| `COOKIE_SECURE` | off | `1` always marks the sign-in cookie `Secure` (HTTPS only). Off = `Secure` only when the proxy sends `X-Forwarded-Proto: https`. Turn it on when the site is only reached over HTTPS. |
| `PORT` / `HOST` / `DATA_DIR` | `8080` / `0.0.0.0` / `./data` | Where to listen and keep data. WebManager sets these. |

## No password by default: how it stays safe

Unless `SHOP_WRITE_PASSWORD` is set, anyone who can open the page can use and edit the shared data. That is a deliberate
choice for shop notes, so the server defends itself instead of asking for a login:

- Strict validation of every field (including bounded ids and offsets), size limits on requests, row caps on every table,
  and a per-IP limit on writes (the least recently seen addresses are forgotten first when it tracks 5,000).
- Same-origin checks (`Origin` / `Sec-Fetch-Site`) and JSON-only writes, so another website can't make your browser
  change shop data; no CORS headers are sent.
- A strict Content-Security-Policy (no inline scripts or styles) and all stored text is escaped when shown.
- Parameterised SQL only; static files are served from one folder with path-traversal checks.
- **Automatic backups** (on start, every few hours of edits, and before any restore/import) with one-click restore
  and a full JSON export on the Settings & Backups page. Deleting something by mistake is recoverable. The newest 20
  routine snapshots are kept, plus the newest one of each of the last 7 days; the snapshots taken before an import or
  restore are kept separately (the newest 5), so a burst of other backups can't push them out. "Back up now" is limited
  to 5 per hour.

For a locked-down copy, set `SHOP_WRITE_PASSWORD`, or put it behind your reverse proxy's authentication.

## Upgrading from the old version

An existing `cnc.sqlite3` is converted in place on first start (a snapshot is taken first). Your tools, tested settings
and machine limits are kept. From a version-1 database, settings for materials other than aluminum, polycarbonate and
the spoilboard (brass, SRPP, etc.) are dropped from the live data but remain in the pre-upgrade snapshot. Upgrading from
2.0 adds the Materials table (seeded with the same three, under the same names) and changes nothing else; backup files
from 2.0 still restore.

## Releases

Versions (`vMAJOR.MINOR.PATCH`, kept in `VERSION`) and `CHANGELOG.md` are made automatically by
[release-please](https://github.com/googleapis/release-please):

- Start every commit message and PR title with `fix:` (patch) or `feat:` (minor); use `feat!:` for a breaking change.
  Other types (`docs:`, `chore:`, `ci:`, `test:`, `refactor:`...) don't make a release.
- Merge PRs with a **merge commit** (not squash), so every commit is counted.
- release-please keeps one open release PR with the next version and changelog. Merge it to ship: that updates
  `VERSION`, tags `vX.Y.Z` and publishes the GitHub release.

## Layout

```
server.py            HTTP + SQLite backend (no dependencies)
VERSION              release version (written by release-please, shown in the app)
static/              the whole front end (plain JS, no build)
  js/cnc.js          router feeds & speeds model, spoilboard planner      (pure, unit-tested)
  js/shop.js         drills, threads, weights, cut list, bending, units   (pure, unit-tested)
  js/frc.js          motors, drivetrain, mechanisms, belts, wiring, air   (pure, unit-tested)
  js/core.js         safe templating, units, forms (with the "More options" fold), dialogs
  js/page_*.js       the pages
tests/               unittest (server), node:test (calculators, browser via Playwright)
```

## Where the numbers come from

- **OMIO X8** (machine pack): WCP's documentation (2.2 kW, 24,000 rpm, ER20, 100-4,000 mm/min, 565 x 770 x 85 mm, Mach3).
- **FRC rules**: 2025/2026 manuals (115 lb robot limit without bumpers and battery; R622 wire sizes; 60 psi working / 120 psi storage).
- **Motors**: CTRE (Kraken X60), WCP (Kraken X44), REV (NEO, NEO 550, Vortex), VEX/WPILib (Falcon, CIM family).
- **Tap, clearance and drill tables**: Machinery's Handbook values, checked in `tests/calc.test.js`.
- Handbook ranges for drilling/milling speeds, bandsaw tooth selection, bend radius and K-factor, and polycarbonate handling.
