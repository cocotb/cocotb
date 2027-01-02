// Copyright cocotb contributors
// Licensed under the Revised BSD License, see LICENSE for details.
// SPDX-License-Identifier: BSD-3-Clause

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
    assignees: [author],
    // Use the upstream repository for the backport branches.
    fork: true,
    repoForkOwner: "cocotb",
    interactive: false,
  },
  exitCodeOnFailure: false,
});

console.log(JSON.stringify(response, null, 2));

// Backport reports conflicts on the source PR. Unmapped labels give no targets.
const expected = new Set(["merge-conflict-exception", "no-branches-exception"]);
const failed = response.results.filter(
  (result) => result.status === "error" && !expected.has(result.errorCode),
);
if (failed.length > 0) {
  throw new Error(failed.map((result) => result.errorMessage).join(", "));
}
