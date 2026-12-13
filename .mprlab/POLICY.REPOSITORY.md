# Repository Policy Sections

## Repository CI Requirements

Changes to implementations or shared instruction contracts require final full CI. Use equivalent passing pull request CI for the same state or run `make ci` locally.
For read-only audits, use source inspection. For repository guidance changes confined to `.mprlab/`, run the Governor consistency check and `git diff --check`, and review changed prose.
