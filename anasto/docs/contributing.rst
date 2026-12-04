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

Contributors may run the inherited tests independently, including from a local
environment or their own fork, using contributor-funded, non-production
resources and credentials. Anasto does not yet provide a documented shared
runner or setup for doing so. Any such run must still complete the full
required suite and provide the same exact-head evidence; this does not create
an exception to the evidence requirement.

Protected Anasto credentials are for trusted release runs only. Never put
credentials in chat or Git, and do not expose them to fork pull requests.
Contributors running tests must use their own non-production resources and
credentials.

Upstream references
-------------------

The Trino CLA applies when contributing to Trino upstream, not when
contributing to Anasto. See the linked Trino process for upstream contribution
details.
