# nixkeeper-prs

A digest of [nixpkgs](https://github.com/NixOS/nixpkgs)' open pull requests,
sorted by what they change, for [nixkeeper](https://github.com/nixkeeper/nixkeeper):
which ones a maintainer can merge themselves, which are already done in
nixpkgs, which stop the update bot, which duplicate another. nixpkgs gets
about 2,000 PRs a week, and a few percent are never merged nor closed: the
point is surfacing the small, mergeable ones before they're buried.

**A proof of concept**: run hourly, with a plain page at
<https://nixkeeper.github.io/digest-prs/> (not linked from nixkeeper.com yet).

## The digest

On the `data` branch:

- [`data/prs.json`](https://raw.githubusercontent.com/nixkeeper/digest-prs/data/data/prs.json):
  every open PR (`prs`): its number, title, author, draft, dates, base
  branch, head commit, lines added and removed, `changedFiles` and
  `files` (the first 100), labels, `mergeable` (`CONFLICTING`...), `review` (GitHub's
  review decision), `approvedBy`, `ci` (its checks' combined state, which
  ofborg's checks, often queued for weeks, keep `PENDING`), `noPRFailures`
  (nixpkgs CI's own verdict, the commit status `no PR failures`, as the
  merge bot reads it); and
  what the digest makes of it:
  - `buckets`: `update`, `init`, `drop` (by its title, nixpkgs'
    conventions; `drop` only when it removes the package itself: "foo:
    drop", "remove package", "drop in favor of ...", not "drop unused
    bar"), `by-name` (touches only `pkgs/by-name`), `tiny` (at most
    10 lines in 2 files), `bot` (r-ryantm's), `ci-bot` (nixpkgs-ci's), `python`, `haskell`, `node`,
    `nixos`, `lib`, `ci`, `docs` (by path), `treewide` (50 files or more)
  - `packages` (the `pkgs/by-name` ones it touches) and their
    `maintainers` (the channel's index)
  - `update` (`attr`, `from`, `to`, and `now`: what nixpkgs has, master's
    version or else the channel's; a title is an update only with a digit
    on both sides) and `state`. By Nix's own order (`builtins.compareVersions`,
    ported in `nixversions.py` and checked against Nix on every open
    update's versions): `downgrade` (`to` is older), `snapshotToRelease`
    (from an `-unstable-` snapshot to a release, older for Nix: usually a
    deliberate switch back), `preRelease` (newer for Nix, a pre-release for
    libversion: `1.1.0 -> 1.1.0.dev0`). Against nixpkgs now, by nixkeeper's
    order: `superseded` (nixpkgs moved past `from` and has `to` or newer:
    close it), `overtaken` (moved past `from`, not up to `to`: rebase it)
  - `blocksBot`: the title the update bot would use for its next update of
    that package (nixkeeper-updates' queue), when this PR, not the bot's,
    has it: the bot finds it and skips the update
  - `alreadyIn`: an init PR whose attribute nixpkgs has now (the channel's
    index, or master by Hydra's builds): `attr` and `version`; added some
    other way while the PR waited, so a candidate to close
  - `hydraFailing`: the packages it touches (its `pkgs/by-name`
    directories, and an update's or drop's title attribute) whose build
    fails on Hydra now, `{package: {system: reason}}` (the reason from
    nixkeeper-hydra's digest, "" without one): maybe their fix. A PR
    touching many packages can match one in passing
  - `failedBuilds`: on r-ryantm's PRs, the packages that failed to build
    with the update when the bot built what it rebuilds (on x86_64-linux,
    before opening the PR), from nixpkgs-review's result in the PR's text;
    left out when that result is for another commit than the PR's now.
    `failedOnMaster`: those of them that don't build on master either, by
    Hydra: maybe not the update's fault
  - `mergeBot`: when a maintainer can merge it with the
    [merge bot](https://github.com/NixOS/nixpkgs/blob/master/ci/README.md#nixpkgs-merge-bot):
    nixpkgs' CI labels it `2.status: merge-bot eligible` (it knows who's a
    committer, so it also counts committers' PRs and approvals; `label`:
    true), or, without the label, r-ryantm's PRs touching only
    `pkgs/by-name`, into a development branch, no changes requested;
    `ready` (CI green: `noPRFailures`, else `ci` while a PR has no such
    status yet) and the `maintainers` of every package it touches
  - `diff`: the fingerprint of its diff (blob ids and hunk positions left
    out: the same change made on another base is the same)
  - `diffFacts`, read from its diff (`nixkeeper_prs/diffs.py`; a reading
    of the text, not an evaluation): `change` (a fingerprint of the
    changed lines only, no context), `versionOnly` (every changed line is
    a version, hash or revision: a plain bump; also the `version-only`
    bucket), `tags` (migrations in files that existed: `strictDeps`,
    `structuredAttrs`, `revToTag`, `sriHash`, `dropWithLib`, `pyproject`,
    `finalAttrs`, `updateScript`, `pythonImportsCheck`, `byName`), `cves`
    (CVE ids in added lines; also the `cve` bucket), `hints` (in Nix files
    it adds: `rec`, `withLib`, `revNotTag`, `oldHash`,
    `noPythonImportsCheck`)

  and `groups` of duplicates: `sameDiff` (the same fingerprint),
  `sameChange` (the same changed lines with other context, when that's not
  already a same-diff group) and `samePackage` (several open updates or
  inits of one attribute into the same branch, `base`: a backport isn't a
  duplicate of the master update).
- [`data/meta.json`](https://raw.githubusercontent.com/nixkeeper/digest-prs/data/data/meta.json):
  when, how many PRs, how many in each bucket and state, blocking the bot,
  merge-bot eligible and ready, the groups, the diffs read, and the issues
  and merged PRs listed (`issues`, `merged`, `staging`: how many and when,
  `staging.stagingNext` the cycle, and
  `issues.buildFailures` and `issues.updateRequests`: those issues by
  verdict, `issues.updateRequestsTheBotReaches`; `alreadyIn`,
  `hydraFailing` and `failedBuilds`: how many PRs have each; a
  listing that failed keeps the last one, its time saying so).
- [`data/issues.json`](https://raw.githubusercontent.com/nixkeeper/digest-prs/data/data/issues.json):
  every open issue's number and title (`issues`: `[{"n", "title",
  "hydra"?}]`), for counting a package's issues by the words in their
  titles, as nixkeeper does. A build-failure issue (`Build failure: foo on
  Darwin`, nixpkgs' template) has `hydra`: what Hydra builds now on master
  says of it (`nixkeeper_prs/issues.py`, from nixkeeper-hydra's digest):
  `package`, `verdict` (`builds`: every job it concerns, on the platforms
  its title names, is ok: a candidate to close; `failing`, with
  `reasons` by system from the build's log; `waiting`: a dependency failed
  or not finished; `variant`: musl, static, cross..., which Hydra doesn't
  build; `noJob`; `platformNotBuilt`), `systems` checked, and `condition`
  when the title says more than the package and where ("with ROCm", "in a
  non-default store"): only a person can check those. With no Hydra job by
  the title's name, the package is checked under the name it has now
  (`checkedAs`, as Hydra writes it: `python314Packages.foo` for
  `python3Packages.foo` or an older Python's `python311Packages.foo`,
  `borgbackup` for `borgbackup-1.2.6`, a rename's new name), else the verdict says why there's none: `removed` (in
  nixpkgs' `pkgs/top-level/aliases.nix`, read from GitHub, with its throw's
  `reason`: a candidate to close), `renamed` (`to`, with no job either),
  `unfree`, `markedBroken`, `notForHydra` (`meta.hydraPlatforms` empty:
  Hydra builds none of those), or still `noJob`. An update request
  (`Update request: foo 1.2.3 → 1.3.0`, nixpkgs' template) has `update`:
  `package`, `from`, `to` (a leading `v` dropped: Nix sorts "v1.2" below
  any number), `now` (master's version, else the channel's), `verdict` by
  Nix's order (`done`: nixpkgs has `to` or newer, a candidate to close;
  `partly`: moved past `from`, not up to `to`; `open`; `notFound`: no
  package by that name; `notVersion`: `to` isn't a version), `prs`: the
  open update PRs for that package, and `bot` when it isn't done and the
  update bot's queue (nixkeeper-updates') has `to` or newer for it: `to`
  (the bot's version) and `by` (the day its next try is expected). The
  queue's versions are Repology's, which now and then matches another
  project of the same name.
- [`data/merged.json`](https://raw.githubusercontent.com/nixkeeper/digest-prs/data/data/merged.json):
  the PRs merged into master since the nixos-unstable channel's commit
  (`revision`, committed at `since`): what master has that the channel
  doesn't yet (`prs`: `[{"n", "title", "draft", "base", "merged", "author",
  "mergedBy", "packages"}]`: who opened it and who merged it, GitHub logins,
  `ghost` for a deleted account; and the `pkgs/by-name` packages its files
  touch, of its first 100: nixkeeper credits an update's fix to them, and
  a build fix likely, to a merged PR that touched the package while it
  failed).
  Listed with GitHub's search in 12-hour windows (it gives at most 1,000
  results).
- [`data/staging.json`](https://raw.githubusercontent.com/nixkeeper/digest-prs/data/data/staging.json):
  the PRs merged into staging or staging-next that master doesn't have yet
  (mass rebuilds: libraries, compilers, glibc), each with where it is
  (`on`: `staging-next` when merged into it, or into staging before the
  open staging-next was cut; `staging` when merged into staging since),
  and the PRs' fields as in `merged.json`. `stagingNext`: the open
  staging-next PR into master (`open`: `{"n", "title", "open", "cut",
  "merged"}`, `cut` the day its title names, else when it was opened) and
  the last merged one (`lastMerged`); what was merged into staging before
  its cut (`since`) reached master with it, and isn't listed. Listed a
  week at a time.
- `data/diffs.json`: each PR's fingerprint and diff facts by the head
  commit it was read at, so a diff is read again only when the PR changes.

## How it's made

- Every open PR's details through GitHub's GraphQL API, with the
  `NIXKEEPER_PRS_TOKEN` secret: a fine-grained token with read-only access
  to public repositories (5,000 points an hour; without it, the
  workflow's own token, 1,000). A full sweep (25 PRs a request, ~500
  requests, ~460 points) takes about an hour, as GitHub answers each page
  in seconds: it's done the first time and once a day. Other runs list
  every open PR's number and last update (100 a request, minutes) and read
  the details of those new or updated since again, 25 a request; the
  rest come from the last digest. What changes without updating a PR (its
  checks finishing, its merge state: GitHub works it out lazily, so most
  PRs' `mergeable` is `UNKNOWN`) is caught up by the daily full sweep. The log says how long GitHub takes a request.
- What nixpkgs has: the nixos-unstable channel's package index (versions,
  maintainers), master's versions from
  [nixkeeper-hydra](https://github.com/nixkeeper/digest-builds)'s digest,
  the update bot's queue from
  [nixkeeper-updates](https://github.com/nixkeeper/digest-update-bot)'.
  Versions are ordered as nixkeeper orders them (its code, a flake input).
- Diffs through GitHub's REST API (`pulls/N` as a diff), with the same
  token (its 5,000 requests an hour, apart from GraphQL's points; github.com's
  `pull/N.diff` answers 429 to GitHub Actions after a few dozen), one a
  second, at most 1,500 and 40 minutes a run, counted from when the PRs are
  known; the most recently updated first, small PRs only (at most 50 files
  and 2,000 lines): the first runs read the backlog. Told it's too many,
  a run stops asking and leaves the rest for the next.

Every request is one at a time, at most one a second, with a User-Agent
naming this repository. A server error is tried again: twice over half a
minute, or for about four minutes for the other digests' files, which a run
can't do without.

## Running it

```bash
GITHUB_TOKEN=... nix run . -- data
```

writes the digest to `data/` (GitHub's GraphQL API needs a token: any
token reading public data). `nix flake check` runs the tests and lint,
`nix fmt` formats.

## AI & automation disclosure

This digest's code and documentation are written with the assistance of an
AI (Claude, by Anthropic), with a person in the loop: nixkeeper's maintainer
decides what to build, and reviews and tests every change before it's
merged. The digest itself is automation: a scheduled workflow that reads
public sources and publishes what it finds. It never comments on, closes or
merges anything in nixpkgs. Its checks (an issue that looks done, a PR ready
for the merge bot, one blocking the update bot) are hints for a person to
check, not decisions.

## License

MIT
