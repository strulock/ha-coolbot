# Plan — ha-coolbot

Home Assistant custom integration for CoolBot, published through HACS. It
depends on [pycoolbot](https://github.com/strulock/pycoolbot), pinned in
`custom_components/coolbot/manifest.json` (`pycoolbot==0.3.0`).

## CI today

- `validate.yml` on every push and PR, plus weekly: hassfest, the HACS action,
  and a test job (ruff check, ruff format check, pytest with coverage, mypy).
- Dependabot: weekly `pip` (ruff and mypy grouped) and `github-actions`.

## CI and repo gates (recommended 2026-12-10)

- [ ] **Pin the branch-tracking actions.** `home-assistant/actions/hassfest@master`
      and `hacs/action@main` run whatever is on those branches; pin them (and
      `checkout` / `setup-python`) to commit SHAs. Dependabot keeps SHA pins
      current.
- [ ] **Ruleset on `main`** requiring *Home Assistant manifest*, *HACS* and
      *Tests*, with an admin bypass. Free on a public repo.
- [ ] **Turn on Dependabot security updates** (off today).
- [ ] **pycoolbot bumps.** Dependabot's `pip` update reads
      `requirements_test.txt`, not `manifest.json`, so a new pycoolbot release
      isn't proposed. Bump the manifest pin by hand with each pycoolbot release,
      or add a job that installs pycoolbot from its `main` to catch breakage
      early.
- [ ] **Releases.** If HACS users install from GitHub releases, cut them only
      from a commit with green checks (the ruleset makes `main` that commit).
