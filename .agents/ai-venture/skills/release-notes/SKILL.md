---
name: release-notes
description: Write or update a project's changelog or release notes before a release or after a change. Use whenever an entry for users is added or edited, in any changelog, release notes, store listing, plugin readme, or release page.
---

# Release Notes

Release notes are for the people who use the project. They read them once, quickly, to decide
whether to update and what will look or behave differently afterwards. Write each entry for that
reader, measured against what that reader actually has installed.

## 1. Start from the current public release

The baseline is the version users actually have, not the last entry in the repository.

- Before writing, look up online which version is public: the package registry, app store,
  plugin directory, GitHub Releases, or the latest published tag, whichever this project ships
  through. If you cannot reach it, say so and ask; do not assume the last changelog entry is
  public.
- Everything changed since that public version goes into ONE entry for the upcoming version.
- If the repository already holds several unreleased entries, merge them into one and reuse or
  rename that version number in place. Do not stack a new entry on top of unreleased ones.

## 2. Write for users, not developers

- Users skim. They want to know roughly what changed, not the details.
- One short line per item, in plain language. No internal names, file names, class names, or
  refactors.
- Group the lines under New, Changed, and Fixed. Aim for about 3 to 8 lines in total.
- Leave out minor items: small tweaks, internal cleanups, test changes, and docs-only changes.

## 3. Report only fixes to things that were public

A bug introduced and fixed between two public releases was never seen by users, so it is not a
Fixed item. At most it shapes how the new feature is described.

## 4. Always call out changes to default behavior or appearance

Put them under Changed. Say what users will notice, and say in one phrase how to get the old
behavior back if that is possible.

## 5. Credit external contributors and reporters

When someone outside the team requested or tested a feature, credit them briefly on that line,
for example "thanks @name".

## 6. Write the short upgrade notice, if the format has one

When the format has an upgrade notice or release summary, write one or two sentences on the most
visible changes, plus any default change users must know about before updating.

## 7. Keep the project's format and the platform's limits

Follow the existing layout of the project's changelog file: headings, version and date style,
ordering, and markup. Respect any length limit of the target platform. Do not invent a new layout.

## 8. Re-read as a user before finishing

Read the entry as a user who only knows the public version. Every line must make sense to them,
nothing important may be missing, and nothing trivial may be included. Fix the entry until all
three hold.

## Project specifics

A project may keep its own skill for one product's changelog (file name, sections, platform
limits). Load it as well; it adds detail and never replaces these rules.
