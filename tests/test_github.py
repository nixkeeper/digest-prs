"""Reading nixpkgs' open PRs (github.py), the sources (sources.py), and a
run's diffs (cli.read_diffs)."""

import gzip
import io
import json
import sys
import time
import unittest
import urllib.error
from unittest import mock

from nixkeeper_prs import cli, fetch, github, sources

NODE = {
    "number": 7,
    "title": "foo: 1.0 -> 1.1",
    "isDraft": False,
    "createdAt": "2026-10-01T00:00:00Z",
    "updatedAt": "2026-10-02T00:00:00Z",
    "author": {"login": "r-ryantm"},
    "baseRefName": "master",
    "headRefOid": "abc",
    "additions": 2,
    "deletions": 2,
    "changedFiles": 1,
    "mergeable": "MERGEABLE",
    "reviewDecision": "APPROVED",
    "labels": {"nodes": [{"name": "10.rebuild-linux: 1-10"}]},
    "files": {"nodes": [{"path": "pkgs/by-name/fo/foo/package.nix"}]},
    "latestOpinionatedReviews": {
        "nodes": [
            {"state": "APPROVED", "author": {"login": "bob"}},
            {"state": "COMMENTED", "author": {"login": "carol"}},
        ]
    },
    "commits": {
        "nodes": [
            {
                "commit": {
                    "statusCheckRollup": {"state": "PENDING"},
                    "status": {"context": {"state": "SUCCESS"}},
                }
            }
        ]
    },
}


def page(nodes, more, cursor="c"):
    return {
        "repository": {
            "pullRequests": {
                "totalCount": 2,
                "pageInfo": {"hasNextPage": more, "endCursor": cursor},
                "nodes": nodes,
            }
        },
        "rateLimit": {"remaining": 900},
    }


class GraphQL(unittest.TestCase):
    def test_a_pr(self):
        p = github.pr(NODE)
        self.assertEqual(
            (p["n"], p["author"], p["approvedBy"], p["ci"], p["noPRFailures"]),
            (7, "r-ryantm", ["bob"], "PENDING", "SUCCESS"),
        )
        self.assertEqual(p["files"], ["pkgs/by-name/fo/foo/package.nix"])

    def test_every_page(self):
        second = {**NODE, "number": 8, "author": None, "commits": {"nodes": []}}
        answers = [page([NODE], True), page([second], False)]
        with mock.patch.object(fetch, "graphql", side_effect=answers) as asked:
            prs, total = github.open_prs("token")
        self.assertEqual([p["n"] for p in prs], [7, 8])
        self.assertEqual(
            (prs[1]["author"], prs[1]["ci"], prs[1]["noPRFailures"]),
            ("ghost", None, None),
        )
        self.assertEqual(total, 2)
        self.assertEqual(asked.call_args_list[1].args[1]["cursor"], "c")


class FailedBuilds(unittest.TestCase):
    """The packages an update breaks, from the update bot's PR text."""

    HEAD = "a" * 40
    BODY = """### Pre-merge build results

This gives evidence on whether the upgrade will break dependent packages.

## `nixpkgs-review` result

Command: `nixpkgs-review --extra-nixpkgs-config '{ allowBroken = false; }'`
Commit: `%s`

---
### `x86_64-linux`
<details>
  <summary>%s 2 packages failed to build:</summary>
  <ul>
    <li>xtensor-blas</li>
    <li>python314Packages.xtensor-python (python314Packages.xtensor-python.dist)</li>
  </ul>
</details>
<details>
  <summary>✅ 1 package built:</summary>
  <ul>
    <li>xtensor</li>
  </ul>
</details>
"""

    def failed(self, body, **more):
        node = {**NODE, "headRefOid": self.HEAD, "body": body, **more}
        return github.pr(node).get("failedBuilds")

    def test_the_failed_ones(self):
        names = ["python314Packages.xtensor-python", "xtensor-blas"]
        for cross in ("❌", ":x:"):  # as the bot writes it, and wrote it
            with self.subTest(cross=cross):
                self.assertEqual(self.failed(self.BODY % (self.HEAD, cross)), names)

    def test_not_a_review_of_an_older_commit(self):
        """The bot moved the PR to a newer version and left its text."""
        self.assertIsNone(self.failed(self.BODY % ("b" * 40, "❌")))

    def test_none(self):
        all_built = (self.BODY % (self.HEAD, "❌")).replace("failed to build", "built")
        for body in (None, "", "no review here", all_built):
            with self.subTest(body=body):
                self.assertIsNone(self.failed(body))

    def test_only_the_bots(self):
        body = self.BODY % (self.HEAD, "❌")
        self.assertIsNone(self.failed(body, author={"login": "someone"}))

    def test_kept_between_full_sweeps(self):
        self.assertIn("failedBuilds", cli.RAW)
        self.assertIn(" body ", github.FIELDS)


class Diffs(unittest.TestCase):
    A = (
        b"diff --git a/f b/f\nindex 1a2b..3c4d 100644\n--- a/f\n+++ b/f\n"
        b"@@ -10,3 +10,3 @@ foo\n-old\n+new\n"
    )

    def test_the_same_change_on_another_base(self):
        moved = self.A.replace(b"1a2b..3c4d", b"9e9e..8f8f").replace(
            b"-10,3 +10,3", b"-42,3 +42,3"
        )
        self.assertEqual(github.diff_hash(self.A), github.diff_hash(moved))
        other = self.A.replace(b"+new", b"+newer")
        self.assertNotEqual(github.diff_hash(self.A), github.diff_hash(other))

    def test_read_once_per_head_newest_first_small_only(self):
        prs = [
            {
                "n": 1,
                "head": "x",
                "updated": "2026-10-01",
                "changedFiles": 1,
                "additions": 1,
                "deletions": 1,
            },
            {
                "n": 2,
                "head": "y",
                "updated": "2026-10-03",
                "changedFiles": 1,
                "additions": 1,
                "deletions": 1,
            },
            {
                "n": 3,
                "head": "z",
                "updated": "2026-10-02",
                "changedFiles": 400,
                "additions": 9000,
                "deletions": 0,
            },
        ]
        cache = {"1": ["x", "aa", {"change": "c"}], "99": ["gone", "bb", {}]}
        with mock.patch.object(github, "diff", return_value=self.A) as got:
            read, pending = cli.read_diffs(prs, cache, time.monotonic(), "t")
        got.assert_called_once_with(2, "t")  # 1 read at its head, 3 too big
        self.assertEqual((read, pending), (1, 0))
        self.assertNotIn("99", cache)  # no longer open
        self.assertEqual(cache["2"][0], "y")
        self.assertIn("change", cache["2"][2])  # its facts, read with it

    def test_read_again_for_their_facts(self):
        """A diff read before facts were kept: read again at the same head."""
        prs = [
            {
                "n": 1,
                "head": "x",
                "updated": "2026-10-01",
                "changedFiles": 1,
                "additions": 1,
                "deletions": 1,
            }
        ]
        cache = {"1": ["x", "aa"]}
        with mock.patch.object(github, "diff", return_value=self.A):
            cli.read_diffs(prs, cache, time.monotonic(), "t")
        self.assertEqual(len(cache["1"]), 3)


class Sources(unittest.TestCase):
    def test_master_versions_by_pname(self):
        index = {"wesnoth": {"pname": "wesnoth", "version": "1.18.8"}}
        csv_text = (
            "attr,system,build,status,finished,name\n"
            "wesnoth,x86_64-linux,1,ok,,wesnoth-1.18.9\n"
            "wesnoth,aarch64-linux,2,ok,,wesnoth-1.18.10\n"
        )
        with mock.patch.object(
            fetch, "get", return_value=gzip.compress(csv_text.encode())
        ):
            rows = sources.hydra()
        self.assertEqual(sources.master(index, rows), {"wesnoth": "1.18.9"})
        self.assertEqual(
            sources.jobs(rows)["wesnoth"]["aarch64-linux"],
            {"attr": "wesnoth", "status": "ok", "build": "2"},
        )

    def test_queue(self):
        body = {
            "updatedAt": "2026-10-08T00:00:00+00:00",
            "cycleDays": 10,
            "positions": 1000,
            "queue": {
                "unciv": {
                    "position": 400,
                    "candidates": [["4.22.5", "4.22.7", "url"]],
                }
            },
        }
        data = gzip.compress(json.dumps(body).encode())
        with mock.patch.object(fetch, "get", return_value=data):
            self.assertEqual(
                sources.queue(),
                {"unciv": {"candidates": [["4.22.5", "4.22.7"]], "by": "2026-10-12"}},
            )

    def test_alias(self):
        self.assertEqual(
            sources.canonical("python3Packages.foo"), "python314Packages.foo"
        )

    def test_python_set_is_the_default_python(self):
        # The flake runs the tests with nixpkgs' python3: when an update of
        # nixpkgs changes it, sources.PYTHON_PACKAGES has to follow.
        default = f"python{sys.version_info.major}{sys.version_info.minor}Packages."
        self.assertEqual(sources.PYTHON_PACKAGES, default)


if __name__ == "__main__":
    unittest.main()


class Sweep(unittest.TestCase):
    NOW = cli.datetime.fromisoformat("2026-10-09T12:00:00+00:00")

    def old(self, n, updated, **more):
        return {**github.pr({**NODE, "number": n, "updatedAt": updated}), **more}

    def test_full_without_a_last_digest_or_when_a_day_old(self):
        with mock.patch.object(github, "open_prs", return_value=([], 0)) as full:
            self.assertEqual(cli.sweep(None, None, self.NOW, "t")[1], "full")
            day_old = "2026-10-08T11:00:00+00:00"
            self.assertEqual(
                cli.sweep([self.old(1, "u")], day_old, self.NOW, "t")[1], "full"
            )
        self.assertEqual(full.call_count, 2)

    def test_only_the_changed_read_again(self):
        previous = [
            self.old(1, "2026-10-08T00:00:00Z", buckets=["update"]),  # unchanged
            self.old(2, "2026-10-08T00:00:00Z"),  # updated since
            self.old(3, "2026-10-08T00:00:00Z", ci="PENDING"),  # left to the full sweep
            self.old(4, "2026-10-08T00:00:00Z"),  # closed since
        ]
        listed = {
            1: "2026-10-08T00:00:00Z",
            2: "2026-10-09T00:00:00Z",
            3: "2026-10-08T00:00:00Z",
            5: "2026-10-09T00:00:00Z",  # new
        }
        fresh = [self.old(n, listed[n]) for n in (2, 5)]
        with (
            mock.patch.object(github, "open_list", return_value=listed),
            mock.patch.object(github, "details", return_value=fresh) as read,
            mock.patch("sys.stderr"),
        ):
            prs, how, total = cli.sweep(
                previous, "2026-10-09T06:00:00+00:00", self.NOW, "t"
            )
        self.assertEqual(sorted(read.call_args.args[0]), [2, 5])
        self.assertEqual((how, total), ("changed", 4))
        self.assertEqual([p["n"] for p in prs], [1, 2, 3, 5])
        # The last digest's worked-out facts aren't carried: analyse redoes them.
        self.assertNotIn("buckets", prs[0])

    def test_details_by_number(self):
        answer = {
            "repository": {
                "p7": {**NODE, "state": "OPEN"},
                "p8": {**NODE, "number": 8, "state": "CLOSED"},
                "p9": None,
            }
        }
        with mock.patch.object(fetch, "graphql", return_value=answer) as asked:
            found = github.details([9, 7, 8], "t")
        self.assertEqual([p["n"] for p in found], [7])
        query = asked.call_args.args[0]
        self.assertIn("p7: pullRequest(number: 7)", query)
        self.assertIn("p9: pullRequest(number: 9)", query)


class RateLimit(unittest.TestCase):
    def test_too_many_requests_stops_the_diffs(self):
        prs = [
            {
                "n": n,
                "head": "h",
                "updated": "2026-10-01",
                "changedFiles": 1,
                "additions": 1,
                "deletions": 1,
            }
            for n in range(5)
        ]
        limited = fetch.RateLimited("429")
        with (
            mock.patch.object(github, "diff", side_effect=limited) as got,
            mock.patch("sys.stderr"),
        ):
            read, pending = cli.read_diffs(prs, {}, time.monotonic(), "t")
        self.assertEqual((got.call_count, read, pending), (1, 0, 5))

    def test_a_429_is_rate_limited(self):
        import io
        import urllib.error

        err = urllib.error.HTTPError("u", 429, "Too Many", {}, io.BytesIO(b""))
        with (
            mock.patch.object(fetch, "_open", side_effect=err),
            self.assertRaises(fetch.RateLimited),
        ):
            fetch.get("https://api.github.com/x", tok="t")


class GitHubHiccups(unittest.TestCase):
    """GraphQL queries are tried again on GitHub's secondary rate limit and on
    "something went wrong", not on the hour's limit or a wrong query."""

    def error(self, code, headers=None, body=b""):
        return urllib.error.HTTPError("u", code, "x", headers or {}, io.BytesIO(body))

    def answer(self, body):
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = json.dumps(body).encode()
        return resp

    def test_secondary_limit_waits_and_tries_again(self):
        limited = self.error(403, {"Retry-After": "30"}, b"secondary rate limit")
        with (
            mock.patch(
                "urllib.request.urlopen",
                side_effect=[limited, self.answer({"data": 1})],
            ),
            mock.patch("time.sleep") as slept,
            mock.patch("sys.stderr"),
        ):
            self.assertEqual(fetch.graphql("q", {}, "t"), 1)
        self.assertIn(mock.call(30.0), slept.call_args_list)

    def test_secondary_limit_wait(self):
        self.assertEqual(fetch.secondary_limit_wait(self.error(429)), fetch.LIMIT_WAIT)
        long = self.error(403, {"Retry-After": "9999"})
        self.assertEqual(fetch.secondary_limit_wait(long), fetch.MAX_LIMIT_WAIT)
        spent = self.error(403, {"x-ratelimit-remaining": "0"})
        self.assertIsNone(fetch.secondary_limit_wait(spent))
        self.assertIsNone(fetch.secondary_limit_wait(self.error(404)))

    def test_the_hours_limit_isnt_waited_for(self):
        spent = self.error(403, {"x-ratelimit-remaining": "0"})
        with (
            mock.patch("urllib.request.urlopen", side_effect=spent) as asked,
            mock.patch("time.sleep"),
            self.assertRaises(urllib.error.HTTPError),
        ):
            fetch.graphql("q", {}, "t")
        self.assertEqual(asked.call_count, 1)

    def test_something_went_wrong_is_tried_again(self):
        wrong = {
            "errors": [{"message": fetch.SOMETHING_WENT_WRONG + " on 2026-11-28."}]
        }
        answers = [self.answer(wrong), self.answer({"data": 2})]
        with (
            mock.patch("urllib.request.urlopen", side_effect=answers),
            mock.patch("time.sleep"),
            mock.patch("sys.stderr"),
        ):
            self.assertEqual(fetch.graphql("q", {}, "t"), 2)

    def test_other_graphql_errors_stop(self):
        bad = {"errors": [{"message": "Field 'x' doesn't exist"}]}
        with (
            mock.patch(
                "urllib.request.urlopen", return_value=self.answer(bad)
            ) as asked,
            mock.patch("time.sleep"),
            self.assertRaises(OSError),
        ):
            fetch.graphql("q", {}, "t")
        self.assertEqual(asked.call_count, 1)


class ServerErrors(unittest.TestCase):
    """A file on GitHub's raw file server is tried for longer than the rest."""

    RAW = "https://raw.githubusercontent.com/nixkeeper/digest-builds/data/x"

    def fetched(self, url, failures, code=503):
        """fetch.get(url) after some failures (code None: no answer):
        (what it returned, or the code it gave up on, the seconds waited
        before each retry)."""
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b"file"
        errors = [
            urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(b""))
            if code
            else urllib.error.URLError("connection reset")
            for _ in range(failures)
        ]
        with (
            mock.patch("urllib.request.urlopen", side_effect=[*errors, resp]),
            mock.patch.object(fetch, "_pace"),
            mock.patch("time.sleep") as slept,
            mock.patch("sys.stderr"),
        ):
            try:
                result = fetch.get(url)
            except urllib.error.URLError as e:
                result = getattr(e, "code", None)
        return result, [call.args[0] for call in slept.call_args_list]

    def test_a_raw_file_outlasts_a_short_outage(self):
        waits = list(fetch.RAW_RETRY_DELAYS)
        self.assertEqual(self.fetched(self.RAW, 5), (b"file", waits))
        self.assertGreaterEqual(sum(waits), 200)

    def test_a_raw_file_is_given_up_in_the_end(self):
        waits = list(fetch.RAW_RETRY_DELAYS)
        self.assertEqual(self.fetched(self.RAW, 6), (503, waits))

    def test_a_missing_raw_file_isnt_tried_again(self):
        self.assertEqual(self.fetched(self.RAW, 1, code=404), (404, []))

    def test_no_answer_is_tried_again_too(self):
        waits = list(fetch.RAW_RETRY_DELAYS)
        self.assertEqual(self.fetched(self.RAW, 5, code=None), (b"file", waits))
        self.assertEqual(self.fetched(self.RAW, 6, code=None), (None, waits))

    def test_the_api_keeps_its_short_retries(self):
        api = "https://api.github.com/x"
        self.assertEqual(self.fetched(api, 2), (b"file", [10, 20]))
        self.assertEqual(self.fetched(api, 3), (503, [10, 20]))


class IssuesAndMerged(unittest.TestCase):
    def test_open_issues_every_page(self):
        pages = [
            {
                "repository": {
                    "issues": {
                        "totalCount": 2,
                        "pageInfo": {"hasNextPage": True, "endCursor": "c"},
                        "nodes": [{"number": 1, "title": "wesnoth: crashes"}],
                    }
                }
            },
            {
                "repository": {
                    "issues": {
                        "totalCount": 2,
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [{"number": 2, "title": "foo: build failure"}],
                    }
                }
            },
        ]
        with mock.patch.object(fetch, "graphql", side_effect=pages):
            self.assertEqual(
                github.open_issues("t"),
                [
                    {"n": 1, "title": "wesnoth: crashes"},
                    {"n": 2, "title": "foo: build failure"},
                ],
            )

    def test_merged_in_windows(self):
        start = cli.datetime.fromisoformat("2026-10-08T00:00:00+00:00")
        end = cli.datetime.fromisoformat("2026-10-09T06:00:00+00:00")  # 30 hours
        node = {
            "number": 5,
            "title": "foo: 1.0 -> 1.1",
            "isDraft": False,
            "baseRefName": "master",
            "mergedAt": "2026-10-08T03:00:00Z",
            "author": {"login": "r-ryantm"},
            "mergedBy": None,  # a deleted account
            "files": {
                "nodes": [
                    {"path": "pkgs/by-name/fo/foo/package.nix"},
                    {"path": "pkgs/by-name/fo/foo/fix.patch"},
                    {"path": "nixos/tests/foo.nix"},
                ]
            },
        }
        answer = {
            "search": {
                "issueCount": 1,
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [node],
            }
        }
        with mock.patch.object(fetch, "graphql", return_value=answer) as asked:
            found = github.merged_since(start, end, "t")
        self.assertEqual(asked.call_count, 3)  # 12 + 12 + 6 hours
        self.assertIn(
            "merged:2026-10-08T00:00:00Z..2026-10-08T12:00:00Z",
            asked.call_args_list[0].args[1]["q"],
        )
        self.assertEqual(
            found[0],
            {
                "n": 5,
                "title": "foo: 1.0 -> 1.1",
                "draft": False,
                "base": "master",
                "merged": "2026-10-08T03:00:00Z",
                "author": "r-ryantm",
                "mergedBy": "ghost",
                "packages": ["foo"],
            },
        )
        too_many = {"search": {**answer["search"], "issueCount": 1001}}
        with (
            mock.patch.object(fetch, "graphql", return_value=too_many),
            self.assertRaises(OSError),
        ):
            github.merged_since(start, end, "t")

    def test_merged_into_staging_a_week_at_a_time(self):
        start = cli.datetime.fromisoformat("2026-09-23T00:00:00+00:00")
        end = cli.datetime.fromisoformat("2026-10-16T00:00:00+00:00")  # 23 days
        empty = {
            "search": {
                "issueCount": 0,
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [],
            }
        }
        with mock.patch.object(fetch, "graphql", return_value=empty) as asked:
            github.merged_since(start, end, "t", base="staging")
        self.assertEqual(asked.call_count, 4)  # 7 + 7 + 7 + 2 days
        self.assertIn("base:staging merged:", asked.call_args_list[0].args[1]["q"])

    def test_staging_next_cycles(self):
        answer = {
            "search": {
                "nodes": [
                    {
                        "number": 571813,
                        "title": "staging-next 2026-10-08",
                        "state": "OPEN",
                        "createdAt": "2026-10-08T09:12:00Z",
                        "mergedAt": None,
                    },
                    {
                        "number": 566094,
                        "title": "staging-next",  # no date: when it was opened
                        "state": "MERGED",
                        "createdAt": "2026-09-23T10:00:00Z",
                        "mergedAt": "2026-09-28T17:40:27Z",
                    },
                ]
            }
        }
        with mock.patch.object(fetch, "graphql", return_value=answer):
            cycles = github.staging_next_cycles("t")
        self.assertEqual(
            [(c["n"], c["open"], c["cut"], c["merged"]) for c in cycles],
            [
                (571813, True, "2026-10-08T00:00:00Z", None),
                (566094, False, "2026-09-23T10:00:00Z", "2026-09-28T17:40:27Z"),
            ],
        )

    def test_where_merged_updates_are(self):
        cycles = [
            {"n": 3, "open": True, "cut": "2026-10-08T00:00:00Z", "merged": None},
            {
                "n": 2,
                "open": False,
                "cut": "2026-09-23T00:00:00Z",
                "merged": "2026-09-28T17:00:00Z",
            },
        ]
        staging = [
            {"n": 10, "merged": "2026-09-20T00:00:00Z"},  # before the last cut: master
            {"n": 11, "merged": "2026-09-30T00:00:00Z"},  # before this cut
            {"n": 12, "merged": "2026-10-12T00:00:00Z"},  # after it
        ]
        staging_next = [
            {"n": 20, "merged": "2026-09-25T00:00:00Z"},  # reached master on 09-28
            {"n": 21, "merged": "2026-10-10T00:00:00Z"},
        ]
        found = cli.on_its_way(cycles, staging, staging_next)
        self.assertEqual(
            [(pr["n"], pr["on"]) for pr in found],
            [(11, "staging-next"), (21, "staging-next"), (12, "staging")],
        )
        # Between cycles (no staging-next open): all still on staging.
        between = cli.on_its_way(cycles[1:], staging, [])
        self.assertEqual(
            [(pr["n"], pr["on"]) for pr in between], [(11, "staging"), (12, "staging")]
        )

    def test_a_failed_staging_listing_keeps_the_last(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            cli.write_json(
                f"{d}/staging.json",
                {"generatedAt": "then", "since": "s", "prs": [{"n": 1}]},
            )
            with (
                mock.patch.object(
                    github, "staging_next_cycles", side_effect=OSError("down")
                ),
                mock.patch("sys.stderr"),
            ):
                self.assertEqual(
                    cli.list_staging(d, "t", "2026-10-16T00:00:00+00:00"),
                    {"count": 1, "at": "then", "stagingNext": None, "since": "s"},
                )

    def test_a_failed_listing_keeps_the_last(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            cli.write_json(
                f"{d}/issues.json", {"generatedAt": "then", "issues": [{"n": 1}]}
            )
            with (
                mock.patch.object(github, "open_issues", side_effect=OSError("down")),
                mock.patch("sys.stderr"),
            ):
                self.assertEqual(
                    cli.list_issues(d, "t", "now", {}, {}, {}, {}, {}),
                    {"count": 1, "at": "then"},
                )
            self.assertEqual(
                cli.read_json(f"{d}/issues.json", {})["generatedAt"], "then"
            )
