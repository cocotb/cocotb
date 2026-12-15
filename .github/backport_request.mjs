// Copyright cocotb contributors
// Licensed under the Revised BSD License, see LICENSE for details.
// SPDX-License-Identifier: BSD-3-Clause

// Backports the pull request named by PR_NUMBER, driven by "backport-create.yml".
//
// This replaces the `sorenlouv/backport-github-action` step that lived in the
// old `backport.yml`: that action takes the source PR from the `pull_request`
// event payload, which a `workflow_run` event does not carry. The module API the
// action wraps is used directly instead, with the same options it passed.
//
// Target branches, labels, the PR title, and the failure comment all come from
// `.backportrc.json` in the repository root, so those stay edit-in-one-place.

import { backportRun } from "backport";

const pullNumber = Number(process.env.PR_NUMBER);
const author = process.env.PR_AUTHOR;
const githubToken = process.env.GITHUB_TOKEN;

if (!Number.isSafeInteger(pullNumber) || pullNumber <= 0) {
  throw new Error(`Invalid source PR number: ${process.env.PR_NUMBER}`);
}
if (!author) {
  throw new Error("No author given for the source pull request.");
}
if (!githubToken) {
  throw new Error("GITHUB_TOKEN is not set.");
}

const response = await backportRun({
  options: {
    githubToken,
    repoOwner: "cocotb",
    repoName: "cocotb",
    pullNumber,
    // Same as the action did: the backport PRs are assigned to the author of
    // the source PR, and pushed as branches of this repository (`cocotb` owns
    // the "fork" it pushes to), not of the user or bot that runs this job.
    assignees: [author],
    fork: true,
    repoForkOwner: "cocotb",
    interactive: false,
  },
  // Failures are reported through the return value below, so that the outcome
  // can be graded instead of the process exit code.
  exitCodeOnFailure: false,
});

console.log(JSON.stringify(response, null, 2));

// These two are normal outcomes, not workflow failures: a merge conflict is
// explained in the comment Backport leaves on the source PR
// (`publishStatusCommentOnFailure` in `.backportrc.json`), and "no branches"
// only happens when no `backport-to:` label matched a target branch.
// The action ignored the same two error codes.
const expected = new Set(["merge-conflict-exception", "no-branches-exception"]);
const failed = response.results.filter(
  (result) => result.status === "error" && !expected.has(result.errorCode),
);
if (failed.length > 0) {
  throw new Error(failed.map((result) => result.errorMessage).join(", "));
}
