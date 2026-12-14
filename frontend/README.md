# CashWater frontend

Blue public showcase and a separate responsive role-based application, built with HTML, CSS and JavaScript modules. Assets are served locally.

## Local review

Run `npm ci` and `npm run dev` inside `frontend`. Open the printed URL: `/` is the public page and `/app.html` is the application. Set `$env:PORT = '0'` for an available port. The Node server binds to loopback and serves only frontend files.

## Simulator and API connection

Default mode is an explicitly labelled browser simulator. Sign-in shortcuts open customer, administrator, operator and technician examples. Simulated OTP: `123456`. Unclaimed sample meter: `CW-1004`, claim code: `CW-DEMO-CLAIM`. Browser simulator data never modifies Django or operates hardware.

Use **Connection settings** to select the API and enter its full base URL, such as `http://127.0.0.1:8000/api/v1/`. Public defaults live in `config.js`; never place secrets there. Add the frontend origin to backend `CLIENT_ORIGINS`. LAN connections require trusted HTTPS. JWTs use session storage; production authentication storage needs a security review.

## Verification

Run `npm test` for landing and simulator acceptance checks with Playwright and installed Google Chrome. Run `npm run test:live` for an isolated Django/PostgreSQL browser integration check. The latter requires the project's Python environment and local PostgreSQL tools, creates a temporary database and cleans it up; the normal database is untouched.

Results and screenshots: project `.local/landing-checks`, `.local/workspace-checks` and `.local/workspace-live-checks`.

See [spec implementation notes](SPEC_IMPLEMENTATION.md) for scope and integration gaps. Image/font provenance is in [assets/README.md](assets/README.md). Vendored `assets/qrcode.js` is qrcode-generator 2.0.4 with its embedded MIT license.
