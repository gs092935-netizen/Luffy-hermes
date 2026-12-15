# Email Verify Skill (from nabilW/Email-Scraping)

## Core Philosophy
- Professional email scraping toolkit with Google My Business integration.
- Playwright rendering for SPAs.
- MX verification and deliverability checks.
- Pluggable deliverability providers (ZeroBounce, NeverBounce, etc.).
- Educational purpose — comply with robots.txt and ToS.

## Patterns for Vikram
- Scrape emails from target sites (agencies, brands, hiring posts).
- MX-verify every email before saving to Master Tracker.
- Reject non-English forms strictly (for form finder).
- HTTP 200 live check before saving any form URL.
- No API keys — free/no-card tools only.
- Respect robots.txt and website terms of service.

## Output Schema
Email, Domain, MX Valid, Source, Country, Language, Status (valid/invalid).
