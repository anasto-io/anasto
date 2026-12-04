Contributing
============

Anasto welcomes contributions. Anasto-specific contribution guidance is
provided here; the inherited `Trino contribution process
<https://trino.io/development/process.html>`_ and repository
``.github/CONTRIBUTING.md`` remain useful for upstream conventions. The
inherited ``.github/DEVELOPMENT.md`` describes upstream Trino development.
These documents are not a substitute for the Anasto requirements below.

Pull requests
-------------

Open pull requests as **Draft** while work or validation is in progress. Mark
a pull request **Ready for review** only when the change is genuinely ready
and all required tests have passed.

Before a change can be considered, provide reproducible evidence that the
full required end-to-end (E2E) test suite completed successfully against the
exact commit at the pull request head. Link the run and its results in the
pull request, including the tested commit and enough details to reproduce the
run. Report skipped, unavailable, or missing tests explicitly; they are not
passes and do not demonstrate full completion. A result from another commit
does not establish validation of the pull request head.

Running cloud E2E tests from a contributor's local environment or own fork,
using contributor-funded, non-production resources and supplying the same
complete suite and evidence, is intended but is not yet available. Do not
interpret this as an exception to the required full-suite evidence.

Protected Anasto credentials are for trusted release runs only. Never put
credentials in chat or Git, and do not expose them to fork pull requests.
Contributors running tests must use their own non-production resources and
credentials.

Upstream references
-------------------

The inherited repository ``.github/CONTRIBUTING.md`` contains Trino's
contribution process and CLA statement. It is an upstream artifact; Anasto
does not require contributors to sign a Trino CLA. Do not conflate that
inherited file with Anasto policy. The proposed change in `PR #19
<https://github.com/anasto-io/anasto/pull/19>`_ is a draft and has not been
merged, so it does not change the current files or adopt a new policy. See the
linked Trino process for upstream contribution details.
