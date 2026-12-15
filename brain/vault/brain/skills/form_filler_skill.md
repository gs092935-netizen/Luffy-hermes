# Form Filler Skill (from w4seemdev/Auto-Fill-Forms)

## Core Philosophy
- Human-in-the-loop job-application autofill agent.
- You always click Submit — never auto-submit.
- Human-review-before-submit tools get 5-15% callback rates; full auto-submit bots get 1-6% and account bans.
- Never guess mandatory info or knockout questions (visa, salary, years of experience, background checks).
- CAPTCHA is a hard handoff point — stop and log, never bypass.

## Patterns for Vikram
- Browser: Playwright with persistent profile.
- Data sources: profile.json + answers.json (local, git-ignored).
- Fill fields field-by-field, never force submit.
- If CAPTCHA or missing mandatory info → skip & log, never guess.
- If screening question unseen → stop, ask, remember answer for next time.
- Log every form: submitted / skipped / captcha / error.

## Output Schema
Form URL, Company, Role, Status (submitted/skipped/captcha/error), Skip reason, Notes, Timestamp.
